"""Tests for the discharge power limit on the number and select entities."""

import asyncio
import json
from functools import partial
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.solakon_one.const import REGISTERS
from custom_components.solakon_one.modbus import SolakonModbusHub
from custom_components.solakon_one.power_limit import i32_to_words
from custom_components.solakon_one.number import (
    NUMBER_ENTITY_DESCRIPTIONS,
    SolakonNumber,
)
from custom_components.solakon_one.select import (
    REMOTE_CONTROL_MODE_SELECT_ENTITY_DESCRIPTION,
    RemoteControlModeSelect,
)

ACTIVE = REGISTERS["remote_active_power"]["address"]
REMOTE_CONTROL = REGISTERS["remote_control"]["address"]

# Positive power discharges, negative charges
FORCE_DISCHARGE = 1
# Positive power charges, negative discharges
FORCE_CHARGE = 3


@pytest.fixture(autouse=True)
def no_state_write():
    """Entities are not added to a hass instance, so there is no state machine."""
    with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
        yield


def make_entry(data: dict[str, Any], device: dict[str, Any] | None = None) -> MagicMock:
    """Create a config entry with a coordinator cache and the values on the device.

    Like the real coordinator, the cache only changes on async_refresh:
    async_request_refresh is debounced and may not read anything after a write.
    """
    entry = MagicMock()
    entry.entry_id = "entry"
    coordinator = entry.runtime_data.coordinator
    coordinator.data = data
    coordinator.last_update_success = True
    coordinator.async_request_refresh = AsyncMock()
    registers = dict(data if device is None else device)

    async def refresh() -> None:
        coordinator.data = dict(registers)

    coordinator.async_refresh = AsyncMock(side_effect=refresh)
    entry.runtime_data.hub.async_write_register = AsyncMock(return_value=True)
    entry.runtime_data.hub.async_write_registers = AsyncMock(return_value=True)
    # The real write path encodes the value and calls the two mocks above
    entry.runtime_data.hub.async_write_value = partial(
        SolakonModbusHub.async_write_value, entry.runtime_data.hub
    )
    return entry


def description(key: str):
    return next(d for d in NUMBER_ENTITY_DESCRIPTIONS if d.key == key)


def select(entry: MagicMock) -> RemoteControlModeSelect:
    return RemoteControlModeSelect(
        entry, {}, REMOTE_CONTROL_MODE_SELECT_ENTITY_DESCRIPTION
    )


def test_static_ranges() -> None:
    assert description("grid_export_power_limit").native_max_value == 800
    # The discharging sign depends on the mode, so the static range allows
    # charging with 1200 W in both directions (#322, #324)
    assert description("remote_active_power").native_min_value == -1200
    assert description("remote_active_power").native_max_value == 1200


async def test_grid_export_power_limit_rejects_more_than_800() -> None:
    entry = make_entry({"remote_control": 0})
    number = SolakonNumber(entry, {}, description("grid_export_power_limit"))

    with pytest.raises(ServiceValidationError):
        await number.async_set_native_value(1200)
    entry.runtime_data.hub.async_write_registers.assert_not_awaited()

    await number.async_set_native_value(800)
    entry.runtime_data.hub.async_write_registers.assert_awaited_once_with(
        REGISTERS["grid_export_power_limit"]["address"], [0, 800]
    )


@pytest.mark.parametrize(
    ("remote_control", "allowed", "rejected"),
    [
        # Positive discharges: up to 800 W, charging with -1200 W is fine
        (FORCE_DISCHARGE, [800, -1200], [810, 1200]),
        # Positive charges: 1200 W is fine (#322, #324), -800 W discharges
        (FORCE_CHARGE, [1200, -800], [-810, -1200]),
        # Remote control off: the limit is applied when a mode is enabled
        (0, [1200, -1200], []),
        # Unknown: both signs limited
        (None, [800, -800], [1200, -1200]),
    ],
)
async def test_remote_active_power_follows_the_direction(
    remote_control: int | None, allowed: list[int], rejected: list[int]
) -> None:
    entry = make_entry({"remote_control": remote_control})
    if remote_control is None:
        entry.runtime_data.coordinator.last_update_success = False
    number = SolakonNumber(entry, {}, description("remote_active_power"))

    for value in rejected:
        with pytest.raises(ServiceValidationError):
            await number.async_set_native_value(value)
    entry.runtime_data.hub.async_write_registers.assert_not_awaited()

    for value in allowed:
        await number.async_set_native_value(value)
    assert entry.runtime_data.hub.async_write_registers.await_count == len(allowed)


async def test_remote_active_power_is_checked_against_the_mode_on_the_device() -> None:
    """The cache still says charge, the refresh after the mode switch was debounced."""
    entry = make_entry(
        {"remote_control": FORCE_CHARGE}, device={"remote_control": FORCE_DISCHARGE}
    )
    number = SolakonNumber(entry, {}, description("remote_active_power"))

    with pytest.raises(ServiceValidationError):
        await number.async_set_native_value(1200)

    entry.runtime_data.hub.async_write_registers.assert_not_awaited()


@pytest.mark.parametrize(
    ("option", "setpoint", "capped"),
    [("1", 1200, 800), ("3", -1200, -800)],
)
async def test_switching_the_mode_caps_the_setpoint_first(
    option: str, setpoint: int, capped: int
) -> None:
    entry = make_entry({"remote_control": 0, "remote_active_power": setpoint})
    hub = entry.runtime_data.hub
    calls: list[tuple] = []

    def record(*args: Any) -> bool:
        calls.append(args)
        return True

    hub.async_write_registers.side_effect = record
    hub.async_write_register.side_effect = record

    await select(entry).async_select_option(option)

    assert calls == [
        (ACTIVE, i32_to_words(capped)),
        (REMOTE_CONTROL, int(option)),
    ]


@pytest.mark.parametrize(("option", "setpoint"), [("1", -1200), ("3", 1200)])
async def test_switching_the_mode_keeps_a_charging_setpoint(
    option: str, setpoint: int
) -> None:
    entry = make_entry({"remote_control": 0, "remote_active_power": setpoint})

    await select(entry).async_select_option(option)

    entry.runtime_data.hub.async_write_registers.assert_not_awaited()
    entry.runtime_data.hub.async_write_register.assert_awaited_once_with(
        REMOTE_CONTROL, int(option)
    )


async def test_the_mode_is_not_enabled_when_the_cap_fails() -> None:
    entry = make_entry({"remote_control": 0, "remote_active_power": 1200})
    entry.runtime_data.hub.async_write_registers.return_value = False

    with pytest.raises(HomeAssistantError):
        await select(entry).async_select_option("1")

    entry.runtime_data.hub.async_write_register.assert_not_awaited()


async def test_switching_the_mode_caps_a_setpoint_the_cache_does_not_know() -> None:
    """The cache still holds 300 W, the refresh after writing 1200 W was debounced."""
    entry = make_entry(
        {"remote_control": FORCE_CHARGE, "remote_active_power": 300},
        device={"remote_control": FORCE_CHARGE, "remote_active_power": 1200},
    )

    await select(entry).async_select_option("1")

    hub = entry.runtime_data.hub
    hub.async_write_registers.assert_awaited_once_with(ACTIVE, [0, 800])
    hub.async_write_register.assert_awaited_once_with(REMOTE_CONTROL, 1)


async def test_the_mode_is_not_enabled_when_the_device_cannot_be_read() -> None:
    entry = make_entry({"remote_control": FORCE_CHARGE, "remote_active_power": 300})
    entry.runtime_data.coordinator.last_update_success = False

    with pytest.raises(HomeAssistantError):
        await select(entry).async_select_option("1")

    entry.runtime_data.hub.async_write_register.assert_not_awaited()


async def test_switching_off_does_not_touch_the_setpoint() -> None:
    entry = make_entry({"remote_control": FORCE_DISCHARGE, "remote_active_power": 800})

    await select(entry).async_select_option("0")

    entry.runtime_data.hub.async_write_registers.assert_not_awaited()
    entry.runtime_data.hub.async_write_register.assert_awaited_once_with(
        REMOTE_CONTROL, 0
    )


async def test_mode_switch_waits_for_a_running_setpoint_write() -> None:
    """A setpoint validated for charging has to land before the cap reads the device."""
    device = {"remote_control": FORCE_CHARGE, "remote_active_power": 300}
    entry = make_entry(dict(device), device=device)
    coordinator = entry.runtime_data.coordinator
    hub = entry.runtime_data.hub

    async def refresh() -> None:
        await asyncio.sleep(0)
        coordinator.data = dict(device)

    async def write_registers(address: int, values: list[int]) -> bool:
        await asyncio.sleep(0)
        device["remote_active_power"] = values[1]
        return True

    async def write_register(address: int, value: int) -> bool:
        device["remote_control"] = value
        return True

    coordinator.async_refresh.side_effect = refresh
    hub.async_write_registers.side_effect = write_registers
    hub.async_write_register.side_effect = write_register

    number = SolakonNumber(entry, {}, description("remote_active_power"))
    await asyncio.gather(
        number.async_set_native_value(1200), select(entry).async_select_option("1")
    )

    assert device == {"remote_control": FORCE_DISCHARGE, "remote_active_power": 800}


@pytest.mark.parametrize(
    ("register_value", "option"),
    [(0, "0"), (1, "1"), (3, "3"), (5, "1"), (7, "3"), (13, "1"), (15, "3"), (2, "0")],
)
def test_mode_select_shows_what_the_device_does(
    register_value: int, option: str
) -> None:
    """The Solakon ONE ignores the target bits, old values map to their direction."""
    entity = select(make_entry({"remote_control": register_value}))

    entity._handle_coordinator_update()

    assert entity.current_option == option


@pytest.mark.parametrize("language", ["en", "de"])
def test_exception_messages_are_translated(language: str) -> None:
    path = (
        Path(__file__).parents[1]
        / "custom_components/solakon_one/translations"
        / f"{language}.json"
    )
    exceptions = json.loads(path.read_text(encoding="utf-8"))["exceptions"]

    assert set(exceptions) >= {
        "discharge_power_limit_exceeded",
        "discharge_setpoint_unknown",
        "discharge_setpoint_write_failed",
    }
