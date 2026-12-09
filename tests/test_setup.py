"""Tests for setting up the config entry and the device info."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from homeassistant.exceptions import ConfigEntryNotReady

from custom_components.solakon_one import (
    async_remove_leftover_devices,
    async_remove_retired_entities,
    async_setup_entry,
)
from custom_components.solakon_one.const import DOMAIN
from custom_components.solakon_one.modbus import SolakonModbusHub
from custom_components.solakon_one.sensor import format_version


def _hub(test_connection: bool = True, setup_error: Exception | None = None):
    hub = MagicMock()
    hub.async_setup = AsyncMock(side_effect=setup_error)
    hub.async_test_connection = AsyncMock(return_value=test_connection)
    hub.async_close = AsyncMock()
    return hub


@pytest.mark.parametrize(
    "hub",
    [_hub(test_connection=False), _hub(setup_error=OSError("refused"))],
)
async def test_failed_setup_closes_the_connection(hub) -> None:
    entry = MagicMock(data={}, options={})
    with (
        patch("custom_components.solakon_one.get_modbus_hub", return_value=hub),
        patch("custom_components.solakon_one.polled_keys", return_value=set()),
        pytest.raises(ConfigEntryNotReady),
    ):
        await async_setup_entry(MagicMock(), entry)

    hub.async_close.assert_awaited_once()


async def test_device_info_comes_from_the_static_registers() -> None:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 30)
    hub._static_data = {"model_name": "SOLAKON ONE", "serial_number": "SN1"}

    assert hub.device_info == {"model": "SOLAKON ONE", "serial_number": "SN1"}


async def test_device_info_without_static_registers_is_empty() -> None:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 30)

    assert hub.device_info == {"model": None, "serial_number": None}


@pytest.mark.parametrize(("raw", "text"), [(0x020A, "2.010"), (0x0100, "1.000")])
def test_format_version(raw: int, text: str) -> None:
    assert format_version(raw) == text


def test_retired_entities_are_removed_from_the_registry() -> None:
    """Entities this version no longer provides don't stay on the device page."""
    registry = MagicMock()
    existing = {
        ("number", "entry_force_power"): "number.solakon_one_force_power",
        ("select", "entry_force_mode"): "select.solakon_one_force_mode",
    }
    registry.async_get_entity_id.side_effect = lambda platform, domain, unique_id: (
        existing.get((platform, unique_id))
    )
    entry = MagicMock(entry_id="entry")

    with patch("custom_components.solakon_one.er.async_get", return_value=registry):
        async_remove_retired_entities(cast(Any, None), entry)

    assert sorted(c.args[0] for c in registry.async_remove.call_args_list) == [
        "number.solakon_one_force_power",
        "select.solakon_one_force_mode",
    ]


def _device(device_id: str, identifier: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=device_id, name=identifier, identifiers={(DOMAIN, identifier)}
    )


def _cleanup(main_registered: bool = True):
    """Run the cleanup on a main device and two leftover sub-devices."""
    main = _device("main", "entry")
    leftovers = [_device("battery", "entry_battery"), _device("grid", "entry_grid")]
    devices = MagicMock()
    entities = MagicMock()
    entities_of = {
        "battery": [SimpleNamespace(entity_id="sensor.solakon_one_battery_power")],
        # A disabled entity is not added, so the platform doesn't move it
        "grid": [SimpleNamespace(entity_id="sensor.solakon_one_grid_meter_power")],
    }
    with (
        patch("custom_components.solakon_one.dr.async_get", return_value=devices),
        patch("custom_components.solakon_one.er.async_get", return_value=entities),
        patch(
            "custom_components.solakon_one.dr.async_entries_for_config_entry",
            return_value=[main, *leftovers] if main_registered else leftovers,
        ),
        patch(
            "custom_components.solakon_one.er.async_entries_for_device",
            side_effect=lambda _, device_id, include_disabled_entities: (
                entities_of[device_id] if include_disabled_entities else []
            ),
        ),
    ):
        async_remove_leftover_devices(cast(Any, None), MagicMock(entry_id="entry"))
    return devices, entities


def test_leftover_sub_devices_are_removed() -> None:
    devices, entities = _cleanup()

    assert devices.async_remove_device.call_args_list == [call("battery"), call("grid")]
    # Their entities move back first, so their registry entries are kept
    assert entities.async_update_entity.call_args_list == [
        call("sensor.solakon_one_battery_power", device_id="main"),
        call("sensor.solakon_one_grid_meter_power", device_id="main"),
    ]


def test_nothing_is_removed_without_the_main_device() -> None:
    devices, entities = _cleanup(main_registered=False)

    devices.async_remove_device.assert_not_called()
    entities.async_update_entity.assert_not_called()
