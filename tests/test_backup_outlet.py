"""Tests for the backup outlet switch."""

from functools import partial
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.solakon_one.const import REGISTERS
from custom_components.solakon_one.modbus import SolakonModbusHub
from custom_components.solakon_one.switch import (
    BACKUP_OUTLET_DESCRIPTION,
    BackupOutletSwitch,
)

EPS_OUTPUT = REGISTERS["eps_output"]["address"]


@pytest.fixture(autouse=True)
def no_state_write():
    """Entities are not added to a hass instance, so there is no state machine."""
    with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
        yield


def make_switch(data: dict[str, Any]) -> tuple[BackupOutletSwitch, MagicMock]:
    entry = MagicMock()
    entry.entry_id = "entry"
    coordinator = entry.runtime_data.coordinator
    coordinator.data = data
    coordinator.last_update_success = True
    coordinator.async_request_refresh = AsyncMock()
    hub = entry.runtime_data.hub
    hub.connected = True
    hub.async_write_register = AsyncMock(return_value=True)
    # The real write path encodes the value and calls the mock above
    hub.async_write_value = partial(SolakonModbusHub.async_write_value, hub)
    switch = BackupOutletSwitch(entry, {}, BACKUP_OUTLET_DESCRIPTION)
    switch._handle_coordinator_update()
    return switch, entry


@pytest.mark.parametrize(
    ("value", "is_on"),
    [
        (0, False),
        # EPS and UPS work the same on the Solakon ONE
        (2, True),
        (3, True),
    ],
)
def test_state_follows_the_register(value: int, is_on: bool) -> None:
    switch, _ = make_switch({"eps_output": value})

    assert switch.is_on is is_on
    assert switch.available


@pytest.mark.parametrize("data", [{"eps_output": 1}, {"eps_output": None}, {}])
def test_unknown_value_is_unavailable(data: dict[str, Any]) -> None:
    switch, _ = make_switch(data)

    assert switch.is_on is None
    assert not switch.available


@pytest.mark.parametrize(
    ("start", "action", "written", "is_on"),
    [
        (0, "async_turn_on", 2, True),
        (3, "async_turn_off", 0, False),
        (2, "async_turn_off", 0, False),
    ],
)
async def test_turning_writes_the_register(
    start: int, action: str, written: int, is_on: bool
) -> None:
    switch, entry = make_switch({"eps_output": start})

    await getattr(switch, action)()

    entry.runtime_data.hub.async_write_register.assert_awaited_once_with(
        EPS_OUTPUT, written
    )
    assert switch.is_on is is_on
    entry.runtime_data.coordinator.async_request_refresh.assert_awaited_once()
