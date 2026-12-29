"""Tests for register batching, the slow read interval and the polled keys."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from custom_components.solakon_one import modbus, polling
from custom_components.solakon_one.binary_sensor import (
    BINARY_SENSOR_ENTITY_DESCRIPTIONS,
)
from custom_components.solakon_one.const import REGISTERS
from custom_components.solakon_one.modbus import (
    SolakonModbusHub,
    compute_register_batches,
)
from custom_components.solakon_one.exceptions import ReadFailed
from custom_components.solakon_one.number import (
    NUMBER_ENTITY_DESCRIPTIONS,
    SolakonNumber,
)
from custom_components.solakon_one.select import (
    REMOTE_CONTROL_MODE_SELECT_ENTITY_DESCRIPTION,
    RemoteControlModeSelect,
)
from custom_components.solakon_one.sensor import SENSOR_ENTITY_DESCRIPTIONS
from custom_components.solakon_one.switch import (
    BACKUP_OUTLET_DESCRIPTION,
    BackupOutletSwitch,
)


def _spans(batches):
    return [(b["address"], b["count"]) for b in batches]


def _default_keys():
    descriptions = (*SENSOR_ENTITY_DESCRIPTIONS, *BINARY_SENSOR_ENTITY_DESCRIPTIONS)
    return polling.CONTROL_KEYS | {
        d.data_key or d.key for d in descriptions if d.entity_registry_enabled_default
    }


def test_default_entities_read_five_fast_and_six_slow_batches() -> None:
    keys = _default_keys()
    fast = compute_register_batches(REGISTERS, slow=False, keys=keys)
    slow = compute_register_batches(REGISTERS, slow=True, keys=keys)

    assert _spans(fast) == [
        (39065, 86),
        (39201, 78),
        (39424, 1),
        (46001, 7),
        (46607, 11),
    ]
    assert _spans(slow) == [
        (36001, 3),
        (37003, 1),
        (37611, 25),
        (38801, 1),
        (38901, 1),
        (39601, 26),
    ]


def test_gaps_are_bridged_only_inside_verified_spans() -> None:
    fast = compute_register_batches(REGISTERS, slow=False)

    assert (39053, 100) in _spans(fast)
    assert (39201, 86) in _spans(fast)
    # The device truncates bridged reads in the 49xxx range
    slow = _spans(compute_register_batches(REGISTERS, slow=True))
    assert (49203, 1) in slow
    assert (49240, 1) in slow
    assert (49079, 1) in _spans(compute_register_batches(REGISTERS, static=True))


def test_firmware_versions_are_read_on_the_slow_interval() -> None:
    """A firmware update changes them while the connection stays up."""
    for key in ("inverter_version", "pv_version", "bms1_version"):
        assert REGISTERS[key].get("interval") == "slow"
        assert not REGISTERS[key].get("static")


class _FakeClient:
    connected = True

    def __init__(self) -> None:
        self.reads: list[int] = []
        # Register values by address, all others read as 0
        self.values: dict[int, int] = {}

    async def read_holding_registers(self, address, count, device_id):
        self.reads.append(address)
        registers = [self.values.get(a, 0) for a in range(address, address + count)]
        return SimpleNamespace(isError=lambda: False, registers=registers)


async def test_slow_registers_are_read_once_per_interval(monkeypatch) -> None:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 1)
    client = _FakeClient()
    hub._client = cast(Any, client)
    hub._static_data = {"model_name": "x", "serial_number": "x"}
    now = [1000.0]
    monkeypatch.setattr(modbus.time, "monotonic", lambda: now[0])

    first = await hub.async_read_registers()
    assert 39601 in client.reads
    assert "pv_total_energy" in first

    client.reads.clear()
    now[0] += modbus.SLOW_INTERVAL - 1
    second = await hub.async_read_registers()
    assert 39601 not in client.reads
    assert second["pv_total_energy"] == first["pv_total_energy"]

    client.reads.clear()
    now[0] += 1
    await hub.async_read_registers()
    assert 39601 in client.reads


async def test_firmware_update_shows_without_reconnect(monkeypatch) -> None:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 1)
    client = _FakeClient()
    client.values[37003] = 0x0205
    hub._client = cast(Any, client)
    hub._static_data = {"model_name": "x", "serial_number": "x"}
    now = [1000.0]
    monkeypatch.setattr(modbus.time, "monotonic", lambda: now[0])
    assert (await hub.async_read_registers())["bms1_version"] == 0x0205

    client.values[37003] = 0x0206
    now[0] += modbus.SLOW_INTERVAL

    assert (await hub.async_read_registers())["bms1_version"] == 0x0206


def test_polled_keys_follow_entity_registry(monkeypatch) -> None:
    entry = SimpleNamespace(entry_id="abc")
    registry_entries = [
        # enabled by default, disabled by the user
        SimpleNamespace(unique_id="abc_battery_soc", disabled_by="user"),
        # disabled by default, enabled by the user
        SimpleNamespace(unique_id="abc_network_status", disabled_by=None),
    ]
    monkeypatch.setattr(polling.er, "async_get", lambda hass: None)
    monkeypatch.setattr(
        polling.er,
        "async_entries_for_config_entry",
        lambda registry, entry_id: registry_entries,
    )

    keys = polling.polled_keys(cast(Any, None), cast(Any, entry))

    assert "battery_soc" not in keys
    assert "network_status" in keys
    # disabled by default and not in the registry
    assert "grid_standard_code" not in keys
    # enabled by default and not in the registry
    assert "battery_power" in keys
    # control registers are always read
    assert polling.CONTROL_KEYS <= keys


class _FailingClient(_FakeClient):
    """Fake client whose reads fail for the given start addresses (all if None)."""

    def __init__(self, failing: set[int] | None = None) -> None:
        super().__init__()
        self.failing = failing

    async def read_holding_registers(self, address, count, device_id):
        self.reads.append(address)
        if self.failing is None or address in self.failing:
            return SimpleNamespace(isError=lambda: True, registers=[])
        return SimpleNamespace(isError=lambda: False, registers=[0] * count)


async def test_read_fails_when_no_fast_batch_is_read() -> None:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 1)
    hub._client = cast(Any, _FailingClient())
    hub._static_data = {"model_name": "x", "serial_number": "x"}

    with pytest.raises(ReadFailed):
        await hub.async_read_registers()


async def test_one_failed_batch_keeps_the_other_values() -> None:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 1)
    first_batch = hub._dynamic_batches[0]
    hub._client = cast(Any, _FailingClient({first_batch["address"]}))
    hub._static_data = {"model_name": "x", "serial_number": "x"}

    data = await hub.async_read_registers()

    assert not {k[0] for k in first_batch["keys"]} & set(data)
    assert {k[0] for k in hub._dynamic_batches[1]["keys"]} <= set(data)


async def test_slow_values_expire_when_their_read_keeps_failing(monkeypatch) -> None:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 1)
    hub._client = cast(Any, _FakeClient())
    hub._static_data = {"model_name": "x", "serial_number": "x"}
    now = [1000.0]
    monkeypatch.setattr(modbus.time, "monotonic", lambda: now[0])
    assert "pv_total_energy" in await hub.async_read_registers()

    slow = {b["address"] for b in hub._slow_batches}
    hub._client = cast(Any, _FailingClient(slow))
    now[0] += 3 * modbus.SLOW_INTERVAL - 1
    assert "pv_total_energy" in await hub.async_read_registers()

    now[0] += 1
    assert "pv_total_energy" not in await hub.async_read_registers()


def _entry(data: dict) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "entry"
    entry.runtime_data.coordinator.data = data
    entry.runtime_data.coordinator.last_update_success = True
    return entry


@pytest.mark.parametrize(
    "make",
    [
        lambda e: SolakonNumber(e, {}, NUMBER_ENTITY_DESCRIPTIONS[0]),
        lambda e: BackupOutletSwitch(e, {}, BACKUP_OUTLET_DESCRIPTION),
        lambda e: RemoteControlModeSelect(
            e, {}, REMOTE_CONTROL_MODE_SELECT_ENTITY_DESCRIPTION
        ),
    ],
)
def test_control_entities_without_value_are_unavailable(make) -> None:
    entity = make(_entry({}))
    with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
        entity._handle_coordinator_update()

    assert not entity.available


def test_control_registers_are_always_polled() -> None:
    """Home Assistant control needs them even with all remote entities disabled."""
    assert {
        "remote_control",
        "remote_active_power",
        "remote_timeout_set",
        "remote_timeout_countdown",
    } <= polling.CONTROL_KEYS


def test_backup_outlet_register_is_always_polled() -> None:
    """The switch reads it; there is no select for the register any more."""
    assert "eps_output" in polling.CONTROL_KEYS
