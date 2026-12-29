"""Tests for Home Assistant control of the battery power."""

import asyncio
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.solakon_one.control import (
    CONTROL_TIMEOUT,
    HomeAssistantControl,
    clamp_setpoint,
)
from custom_components.solakon_one.modbus import encode_register_value
from custom_components.solakon_one.number import (
    CONTROL_POWER_NUMBER_ENTITY_DESCRIPTION,
    ControlPowerNumber,
)
from custom_components.solakon_one.switch import (
    HOME_ASSISTANT_CONTROL_DESCRIPTION,
    HomeAssistantControlSwitch,
)


@pytest.fixture(autouse=True)
def no_state_write():
    """Entities are not added to a hass instance, so there is no state machine."""
    with (
        patch("homeassistant.helpers.entity.Entity.async_write_ha_state"),
        patch("custom_components.solakon_one.control.MODE_WRITE_DELAY", 0),
        patch("custom_components.solakon_one.control.RELEASE_RETRY_DELAY", 0),
    ):
        yield


# Switching off: 0 W, the timeout changes, then the mode
OFF = [
    ("remote_active_power", 0),
    ("remote_timeout_set", CONTROL_TIMEOUT),
    ("remote_control", 0),
]


ACTIVE_ON = {
    "remote_control": 1,
    "remote_timeout_countdown": CONTROL_TIMEOUT - 5,
    "remote_active_power": 0,
}


class FakeHub:
    """Records the writes and applies them to the device registers."""

    def __init__(self, device: dict[str, Any]) -> None:
        self.device = device
        self.max_charge_power = 1200
        self.writes: list[tuple[str, float]] = []
        self.fail = False
        # Writes the device acknowledges but ignores, like the firmware sometimes does
        self.ignored: set[str] = set()
        # Writes that fail while the others go through
        self.failing: set[str] = set()

    async def async_write_value(self, key: str, value: float) -> None:
        if self.fail or key in self.failing:
            raise HomeAssistantError("write failed")
        # Encoded like the real hub, so out of range values fail here too
        encode_register_value(key, value)
        self.writes.append((key, value))
        if key not in self.ignored:
            self.device[key] = value


def make_control(device: dict[str, Any], cache: dict[str, Any] | None = None):
    """Create a control whose coordinator reads the device on async_refresh."""
    hub = FakeHub(device)
    coordinator = MagicMock()
    coordinator.data = dict(device if cache is None else cache)
    coordinator.last_update_success = True
    coordinator.async_request_refresh = AsyncMock()

    async def refresh() -> None:
        coordinator.data = dict(hub.device)

    coordinator.async_refresh = AsyncMock(side_effect=refresh)
    hass = MagicMock()
    hass.tasks = []
    hass.async_create_task = lambda coro: hass.tasks.append(asyncio.ensure_future(coro))
    control = HomeAssistantControl(hass, cast(Any, hub), coordinator)
    return control, hub, coordinator


async def poll(control: HomeAssistantControl, coordinator: MagicMock) -> None:
    """Let the control react to a poll and wait for its writes."""
    coordinator.data = dict(control._hub.device)  # type: ignore[attr-defined]
    control._handle_update()
    await asyncio.gather(*control._hass.tasks)  # type: ignore[attr-defined]
    control._hass.tasks.clear()  # type: ignore[attr-defined]


async def test_enabling_starts_remote_control_with_the_setpoint() -> None:
    control, hub, _ = make_control({"remote_control": 0, "remote_active_power": 1200})
    control.restore(setpoint=-500)

    await control.async_enable()

    # The power first, so the mode never starts with an old value above the limit
    assert hub.writes == [
        ("remote_active_power", 0),
        ("remote_timeout_set", CONTROL_TIMEOUT),
        ("remote_control", 1),
        ("remote_active_power", -500),
    ]
    assert control.enabled


async def test_enabling_is_undone_when_the_device_cannot_be_written() -> None:
    control, hub, _ = make_control({"remote_control": 0})
    hub.fail = True

    with pytest.raises(HomeAssistantError):
        await control.async_enable()

    assert not control.enabled


async def test_enabling_fails_when_the_device_cannot_be_read() -> None:
    control, hub, coordinator = make_control({"remote_control": 0})
    coordinator.async_refresh = AsyncMock()
    coordinator.last_update_success = False

    with pytest.raises(HomeAssistantError):
        await control.async_enable()

    # Only the best-effort off, nothing that could start remote control
    assert hub.writes == OFF
    assert not control.enabled


async def test_disabling_switches_remote_control_off() -> None:
    control, hub, _ = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)

    await control.async_disable()

    assert hub.writes == OFF
    assert not control.enabled


async def test_setpoint_is_written_only_while_enabled() -> None:
    control, hub, _ = make_control(dict(ACTIVE_ON))

    await control.async_set_setpoint(300)
    assert hub.writes == []
    assert control.setpoint == 300

    control.restore(enabled=True)
    await control.async_set_setpoint(-1200)
    assert hub.writes == [("remote_active_power", -1200)]


@pytest.mark.parametrize(
    ("value", "setpoint"),
    [(5000, 1200), (1200, 1200), (-5000, -1200), (-1200, -1200), (799.6, 800)],
)
def test_setpoint_stays_within_the_limits(value: float, setpoint: int) -> None:
    assert clamp_setpoint(value) == setpoint


async def test_poll_does_nothing_while_disabled() -> None:
    control, hub, coordinator = make_control({"remote_control": 0})

    await poll(control, coordinator)

    assert hub.writes == []


async def test_poll_leaves_a_fresh_timeout_alone() -> None:
    control, hub, coordinator = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)

    await poll(control, coordinator)

    assert hub.writes == []


async def test_poll_refreshes_the_timeout_before_it_runs_out() -> None:
    control, hub, coordinator = make_control(
        ACTIVE_ON | {"remote_timeout_countdown": CONTROL_TIMEOUT - 120}
    )
    control.restore(enabled=True)

    await poll(control, coordinator)

    assert hub.writes == [("remote_timeout_set", CONTROL_TIMEOUT)]


async def test_poll_starts_remote_control_again_after_a_device_restart() -> None:
    """None of the remote control registers survives a restart of the device."""
    control, hub, coordinator = make_control(
        {"remote_control": 0, "remote_timeout_countdown": 0, "remote_active_power": 0}
    )
    control.restore(enabled=True, setpoint=400)

    await poll(control, coordinator)

    assert hub.writes == [
        ("remote_active_power", 0),
        ("remote_timeout_set", CONTROL_TIMEOUT),
        ("remote_control", 1),
        ("remote_active_power", 400),
    ]


async def test_poll_writes_a_setpoint_the_device_lost() -> None:
    control, hub, coordinator = make_control(ACTIVE_ON | {"remote_active_power": 0})
    control.restore(enabled=True, setpoint=250)

    await poll(control, coordinator)

    assert hub.writes == [("remote_active_power", 250)]


async def test_poll_accepts_a_value_with_target_bits() -> None:
    """The device ignores the target bits, 5 discharges like 1."""
    control, hub, coordinator = make_control(ACTIVE_ON | {"remote_control": 5})
    control.restore(enabled=True)

    await poll(control, coordinator)

    assert hub.writes == []


async def test_poll_takes_over_from_another_mode() -> None:
    """Someone set force charge with the raw entities while control is on."""
    control, hub, coordinator = make_control(ACTIVE_ON | {"remote_control": 3})
    control.restore(enabled=True, setpoint=100)

    await poll(control, coordinator)

    assert ("remote_control", 1) in hub.writes


async def test_poll_failure_is_tried_again_later() -> None:
    control, hub, coordinator = make_control({"remote_control": 0})
    control.restore(enabled=True)
    hub.fail = True

    await poll(control, coordinator)

    assert control.enabled
    hub.fail = False
    await poll(control, coordinator)
    assert ("remote_control", 1) in hub.writes


def make_control_entry(control: HomeAssistantControl) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "entry"
    entry.runtime_data.control = control
    entry.runtime_data.coordinator.last_update_success = True
    return entry


async def test_switch_follows_and_changes_the_control() -> None:
    control, hub, _ = make_control({"remote_control": 0, "remote_active_power": 0})
    switch = HomeAssistantControlSwitch(
        make_control_entry(control), {}, HOME_ASSISTANT_CONTROL_DESCRIPTION
    )

    assert switch.is_on is False
    await switch.async_turn_on()
    assert switch.is_on is True
    await switch.async_turn_off()
    assert switch.is_on is False
    assert hub.writes[-1] == ("remote_control", 0)


async def test_switch_restores_the_state_without_writing() -> None:
    control, hub, _ = make_control({"remote_control": 0})
    switch = HomeAssistantControlSwitch(
        make_control_entry(control), {}, HOME_ASSISTANT_CONTROL_DESCRIPTION
    )
    switch.hass = MagicMock()
    last = MagicMock()
    last.state = "on"

    with (
        patch.object(switch, "async_get_last_state", AsyncMock(return_value=last)),
        patch(
            "homeassistant.helpers.update_coordinator.CoordinatorEntity.async_added_to_hass",
            AsyncMock(),
        ),
    ):
        await switch.async_added_to_hass()

    assert control.enabled
    assert hub.writes == []


async def test_power_number_shows_and_sets_the_setpoint() -> None:
    control, hub, _ = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)
    number = ControlPowerNumber(
        make_control_entry(control), {}, CONTROL_POWER_NUMBER_ENTITY_DESCRIPTION
    )

    await number.async_set_native_value(-700)

    assert number.native_value == -700
    assert hub.writes == [("remote_active_power", -700)]


def test_power_number_range_is_1200_in_both_directions() -> None:
    assert CONTROL_POWER_NUMBER_ENTITY_DESCRIPTION.native_min_value == -1200
    assert CONTROL_POWER_NUMBER_ENTITY_DESCRIPTION.native_max_value == 1200


async def test_release_switches_remote_control_off_and_keeps_the_state() -> None:
    control, hub, _ = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)

    await control.async_release()

    assert hub.writes == OFF
    # A restart takes over again on the first poll
    assert control.enabled


async def test_release_does_nothing_while_disabled() -> None:
    control, hub, _ = make_control(dict(ACTIVE_ON))

    await control.async_release()

    assert hub.writes == []


async def test_release_does_not_raise_when_the_device_is_gone() -> None:
    control, hub, _ = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)
    hub.fail = True

    await control.async_release()


async def test_start_from_the_other_direction_writes_no_power_before_the_mode() -> None:
    """In mode 3 negative values discharge: no power may land before the mode."""
    control, hub, coordinator = make_control(
        {"remote_control": 3, "remote_timeout_countdown": 600, "remote_active_power": 0}
    )
    control.restore(enabled=True, setpoint=-1000)

    await poll(control, coordinator)

    assert hub.writes == [
        ("remote_active_power", 0),
        ("remote_timeout_set", CONTROL_TIMEOUT),
        ("remote_control", 1),
        ("remote_active_power", -1000),
    ]


async def test_setpoint_change_checks_the_direction_on_the_device() -> None:
    control, hub, _ = make_control(ACTIVE_ON | {"remote_control": 3})
    control.restore(enabled=True)

    await control.async_set_setpoint(-1200)

    assert hub.writes[0] == ("remote_active_power", 0)
    assert ("remote_control", 1) in hub.writes


async def test_no_poll_writes_after_release() -> None:
    control, hub, coordinator = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)

    await control.async_release()
    await poll(control, coordinator)
    await control.async_set_setpoint(300)

    assert hub.writes == OFF


async def test_failed_off_is_tried_again_on_the_next_poll() -> None:
    control, hub, coordinator = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)
    hub.fail = True

    with pytest.raises(HomeAssistantError):
        await control.async_disable()
    assert not control.enabled

    hub.fail = False
    await poll(control, coordinator)
    assert hub.writes == OFF
    await poll(control, coordinator)
    assert hub.writes == OFF


async def test_poll_decides_on_fresh_data_before_writing() -> None:
    """The cache still says direction 1, the device was switched to 3 meanwhile."""
    control, hub, coordinator = make_control(
        {
            "remote_control": 3,
            "remote_timeout_countdown": 600,
            "remote_active_power": -800,
        }
    )
    control.restore(enabled=True, setpoint=-1200)
    coordinator.data = ACTIVE_ON | {"remote_active_power": 0}

    control._handle_update()
    await asyncio.gather(*control._hass.tasks)  # type: ignore[attr-defined]
    control._hass.tasks.clear()  # type: ignore[attr-defined]

    assert hub.writes[0] == ("remote_active_power", 0)
    assert ("remote_control", 1) in hub.writes


async def test_poll_reads_nothing_when_nothing_differs() -> None:
    control, hub, coordinator = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)

    await poll(control, coordinator)

    coordinator.async_refresh.assert_not_awaited()
    assert hub.writes == []


async def test_pending_off_survives_a_restart() -> None:
    control, hub, _ = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)
    hub.fail = True
    with pytest.raises(HomeAssistantError):
        await control.async_disable()
    switch = HomeAssistantControlSwitch(
        make_control_entry(control), {}, HOME_ASSISTANT_CONTROL_DESCRIPTION
    )
    stored = switch.extra_restore_state_data.as_dict()
    assert stored == {"enabled": False, "off_pending": True}

    restarted, hub2, coordinator2 = make_control(dict(ACTIVE_ON))
    restarted.restore(enabled=False, off_pending=stored["off_pending"])
    await poll(restarted, coordinator2)

    assert hub2.writes == OFF


async def test_switch_restores_from_its_stored_data_not_the_entity_state() -> None:
    """The entity state may have been saved as unavailable while the switch was on."""
    control, hub, _ = make_control({"remote_control": 0})
    switch = HomeAssistantControlSwitch(
        make_control_entry(control), {}, HOME_ASSISTANT_CONTROL_DESCRIPTION
    )
    switch.hass = MagicMock()
    last = MagicMock()
    last.state = "unavailable"
    extra = MagicMock()
    extra.as_dict.return_value = {"enabled": True, "off_pending": False}

    with (
        patch.object(switch, "async_get_last_state", AsyncMock(return_value=last)),
        patch.object(
            switch, "async_get_last_extra_data", AsyncMock(return_value=extra)
        ),
        patch(
            "homeassistant.helpers.update_coordinator.CoordinatorEntity.async_added_to_hass",
            AsyncMock(),
        ),
    ):
        await switch.async_added_to_hass()

    assert control.enabled
    assert switch.available
    assert hub.writes == []


async def test_timeout_alternates_so_the_mode_write_is_not_ignored() -> None:
    """The device holds 600 already: 599 is written before the mode."""
    control, hub, coordinator = make_control(
        {"remote_control": 0, "remote_timeout_set": CONTROL_TIMEOUT}
    )
    control.restore(enabled=True)

    await poll(control, coordinator)

    assert hub.writes[1:3] == [
        ("remote_timeout_set", CONTROL_TIMEOUT - 1),
        ("remote_control", 1),
    ]


async def test_off_that_the_device_ignored_is_tried_again() -> None:
    control, hub, coordinator = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)
    hub.ignored.add("remote_control")

    with pytest.raises(HomeAssistantError):
        await control.async_disable()
    assert control.off_pending

    hub.ignored.clear()
    await poll(control, coordinator)
    assert not control.off_pending
    assert hub.device["remote_control"] == 0


async def test_release_tries_again_when_the_device_ignores_the_off() -> None:
    control, hub, _ = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)
    hub.ignored.add("remote_control")

    await control.async_release()

    assert [w for w in hub.writes if w[0] == "remote_control"] == [
        ("remote_control", 0)
    ] * 3


async def test_off_the_device_ignored_leaves_no_power() -> None:
    """On firmware 2.034 the timeout never ends a remote control left behind."""
    control, hub, _ = make_control(ACTIVE_ON | {"remote_active_power": 800})
    control.restore(enabled=True, setpoint=800)
    hub.ignored.add("remote_control")

    await control.async_release()

    assert hub.device["remote_control"] == 1
    assert hub.device["remote_active_power"] == 0


async def test_failed_power_write_does_not_keep_the_off_from_the_device() -> None:
    control, hub, _ = make_control(ACTIVE_ON | {"remote_active_power": 800})
    control.restore(enabled=True, setpoint=800)
    hub.failing.add("remote_active_power")

    await control.async_disable()

    assert hub.device["remote_control"] == 0
    assert not control.off_pending


async def test_failed_release_logs_an_error(caplog: pytest.LogCaptureFixture) -> None:
    control, hub, _ = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)
    hub.fail = True

    await control.async_release()

    assert any(
        r.levelname == "ERROR" and "remote control off" in r.message
        for r in caplog.records
    )


async def test_full_setpoint_waits_for_the_mode_on_the_device() -> None:
    """The device ignores the mode write: -1200 W would discharge in mode 3."""
    control, hub, coordinator = make_control(
        {"remote_control": 3, "remote_timeout_countdown": 600, "remote_active_power": 0}
    )
    control.restore(enabled=True, setpoint=-1200)
    hub.ignored.add("remote_control")

    await poll(control, coordinator)

    assert ("remote_active_power", -1200) not in hub.writes
    assert hub.device["remote_active_power"] == 0

    hub.ignored.clear()
    await poll(control, coordinator)
    assert hub.device == hub.device | {
        "remote_control": 1,
        "remote_active_power": -1200,
    }


async def test_off_changes_a_timeout_the_cache_does_not_show_yet() -> None:
    """Switching on wrote 599, the cached poll still shows 600."""
    control, hub, coordinator = make_control(
        {"remote_control": 0, "remote_timeout_set": CONTROL_TIMEOUT}
    )
    await control.async_enable()
    assert hub.device["remote_timeout_set"] == CONTROL_TIMEOUT - 1
    coordinator.data = coordinator.data | {"remote_timeout_set": CONTROL_TIMEOUT}

    await control.async_disable()

    timeouts = [v for k, v in hub.writes if k == "remote_timeout_set"]
    # The device holds 599 from switching on, the off write changes it
    assert timeouts[-1] != CONTROL_TIMEOUT - 1
    assert hub.device["remote_control"] == 0


async def test_release_reads_the_device_before_writing() -> None:
    """The read reconnects a closed connection, which a write alone doesn't."""
    control, hub, coordinator = make_control(dict(ACTIVE_ON))
    control.restore(enabled=True)
    order: list[str] = []
    refresh = coordinator.async_refresh.side_effect

    async def tracked_refresh() -> None:
        order.append("read")
        await refresh()

    coordinator.async_refresh.side_effect = tracked_refresh
    write = hub.async_write_value

    async def tracked_write(key: str, value: float) -> None:
        order.append(key)
        await write(key, value)

    hub.async_write_value = tracked_write  # type: ignore[method-assign]

    await control.async_release()

    assert order[:4] == [
        "read",
        "remote_active_power",
        "remote_timeout_set",
        "remote_control",
    ]
