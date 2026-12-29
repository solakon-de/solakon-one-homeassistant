"""Tests for the differences between the Solakon ONE and the ONE Pro."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import ServiceValidationError

from custom_components.solakon_one.const import REGISTERS
from custom_components.solakon_one.control import HomeAssistantControl
from custom_components.solakon_one.modbus import SolakonModbusHub
from custom_components.solakon_one.models import (
    entry_title,
    is_one_pro,
    max_charge_power,
    model_name,
    one_pro_design_energy,
)
from custom_components.solakon_one.number import async_setup_entry
from custom_components.solakon_one.power_limit import (
    async_cap_remote_power,
    validate_power,
)

ONE = {"model": "SOLAKON ONE", "serial_number": "3KCV80100000001"}
ONE_PRO = {"model": None, "serial_number": "3K1280100000001"}
DESIGN_ENERGY = REGISTERS["bms1_design_energy"]["address"]


@pytest.mark.parametrize(
    ("device_info", "expected"),
    [
        (ONE_PRO, True),
        ({"model": "x", "serial_number": " 3k1280100000001"}, True),
        ({"model": "WF3000M(800)", "serial_number": None}, True),
        ({"model": "WF-3000-M", "serial_number": ""}, True),
        (ONE, False),
        ({"model": "WF2000M", "serial_number": None}, False),
        ({"model": None, "serial_number": None}, False),
        ({}, False),
    ],
)
def test_is_one_pro(device_info: dict[str, Any], expected: bool) -> None:
    assert is_one_pro(device_info) is expected


def test_model_details() -> None:
    assert (model_name(ONE), entry_title(ONE)) == ("ONE", "Solakon ONE")
    assert (model_name(ONE_PRO), entry_title(ONE_PRO)) == ("ONE Pro", "Solakon ONE Pro")
    assert (max_charge_power(ONE), max_charge_power(ONE_PRO)) == (1200, 2400)


@pytest.mark.parametrize(
    ("reported", "expected"),
    [
        (2110, 2640),
        (4220, 5280),
        (6330, 7920),
        (12660, 15840),
        # Already right, or nothing the firmware reports per module
        (2640, 2640),
        (5280, 5280),
        (10560, 10560),
        (4750, 4750),
        (0, 0),
        (-10, -10),
    ],
)
def test_one_pro_design_energy(reported: float, expected: float) -> None:
    assert one_pro_design_energy(reported) == expected


class DesignEnergyClient:
    """Device that reports one module of 2.11 kWh."""

    connected = True
    identity_fails = False

    async def read_holding_registers(self, address, count, device_id):
        if self.identity_fails and address == 30000:
            return SimpleNamespace(isError=lambda: True, registers=[])
        registers = [0] * count
        if address <= DESIGN_ENERGY < address + count:
            registers[DESIGN_ENERGY - address] = 211
        if address == 30000:
            registers[16:18] = [0x334B, 0x3132]  # "3K12"
        return SimpleNamespace(isError=lambda: False, registers=registers)


@pytest.mark.parametrize(("device_info", "energy"), [(ONE, 2110), (ONE_PRO, 2640)])
async def test_hub_reports_the_capacity_of_the_model(
    device_info: dict[str, Any], energy: float
) -> None:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 1)
    hub._client = cast(Any, DesignEnergyClient())
    hub._static_data = {
        "model_name": device_info["model"],
        "serial_number": device_info["serial_number"],
    }

    # The second poll takes the slow value from the cache
    for _ in range(2):
        data = await hub.async_read_registers()
        assert data["bms1_design_energy"] == energy


async def test_a_failed_identity_read_is_repeated_and_never_forgets_the_model() -> None:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 1)
    client = DesignEnergyClient()
    hub._client = cast(Any, client)

    client.identity_fails = True
    assert (await hub.async_read_registers())["bms1_design_energy"] == 2110
    assert hub._static_data  # the other static registers were read
    client.identity_fails = False
    assert (await hub.async_read_registers())["bms1_design_energy"] == 2640
    # Reconnect
    client.identity_fails = True
    await hub._async_read_static_registers()
    assert (await hub.async_read_registers())["bms1_design_energy"] == 2640
    assert hub.max_charge_power == 2400


@pytest.mark.parametrize(("device_info", "charge"), [(ONE, 1200), (ONE_PRO, 2400)])
async def test_number_ranges_follow_the_model(
    device_info: dict[str, Any], charge: int
) -> None:
    entry = MagicMock(entry_id="entry", data={})
    entry.runtime_data.hub.device_info = device_info
    entry.runtime_data.hub.max_charge_power = charge
    added = MagicMock()

    await async_setup_entry(cast(Any, None), entry, added)

    ranges = {
        e.entity_description.key: (e.native_min_value, e.native_max_value)
        for e in added.call_args.args[0]
    }
    assert ranges["control_power"] == (-charge, 1200)
    assert ranges["remote_active_power"] == (-charge, charge)
    assert ranges["grid_export_power_limit"] == (0, 1200)


def test_one_pro_only_charges_with_more_power() -> None:
    validate_power("remote_active_power", -2400, 1, 2400)
    validate_power("remote_active_power", 2400, 3, 2400)
    for value, mode in ((-2401, 1), (1201, 1), (2401, 3), (-1201, 3), (2400, None)):
        with pytest.raises(ServiceValidationError):
            validate_power("remote_active_power", value, mode, 2400)


async def test_one_pro_setpoint_is_capped_when_the_direction_changes() -> None:
    hub = MagicMock(async_write_registers=AsyncMock(return_value=True))

    await async_cap_remote_power(hub, {"remote_active_power": -2400}, 1, 2400)
    hub.async_write_registers.assert_not_awaited()

    await async_cap_remote_power(hub, {"remote_active_power": 2400}, 1, 2400)
    hub.async_write_registers.assert_awaited_once_with(46003, [0, 1200])


async def test_one_pro_control_setpoint() -> None:
    hub = MagicMock(max_charge_power=2400)
    control = HomeAssistantControl(MagicMock(), hub, MagicMock())

    await control.async_set_setpoint(-5000)
    assert control.setpoint == -2400
    await control.async_set_setpoint(5000)
    assert control.setpoint == 1200
    control.restore(setpoint=-2000)
    assert control.setpoint == -2000
