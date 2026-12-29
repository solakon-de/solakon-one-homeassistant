"""Home Assistant control of the Solakon ONE's battery power.

While control is on, Home Assistant holds the device in remote control with a
power setpoint: positive values discharge, negative values charge.

The device needs three registers for that: remote control (46001), the
timeout (46002) and the power (46003). The timeout counts down and switches
remote control off at 0, which also clears 46001 and 46003; only writing 46002
restarts it. None of them survives a restart of the device (2026-12).

So on every poll the registers are checked and written again where they
differ. A short timeout is meant to make the device fall back to its own work
mode and energy plans soon after Home Assistant stops refreshing it, but on
inverter firmware 2.034 the countdown does not run (tested 2026-12-09), so
remote control is also switched off when Home Assistant stops or the config
entry is unloaded.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from typing import Any, cast

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .coordinator import SolakonDataCoordinator
from .modbus import SolakonModbusHub
from .models import MAX_CHARGE_POWER
from .power_limit import (
    async_fresh_data,
    discharge_lock,
    setpoint_range,
)
from .remote_control import register_value_to_simple_mode

_LOGGER = logging.getLogger(__name__)

# Remote control on, positive power = discharge (bit 1 = 0)
CONTROL_REGISTER_VALUE = 1
# Seconds until the device takes over again when Home Assistant stops
CONTROL_TIMEOUT = 600
# The timeout is written again once it has counted down by this many seconds
TIMEOUT_REFRESH_AFTER = 60
# The firmware sometimes ignores a write to 46001 when 46002 doesn't change
# with it (field reports, D4nte85/Solakon-One-Nulleinspeisung-integration):
# the timeout alternates between CONTROL_TIMEOUT and one less before every mode
# write, which follows after this many seconds.
MODE_WRITE_DELAY = 1.0
# Attempts to switch remote control off when Home Assistant stops, seconds apart
RELEASE_ATTEMPTS = 3
RELEASE_RETRY_DELAY = 2.0
# Registers the control reads on every poll
REGISTER_KEYS = (
    "remote_control",
    "remote_timeout_set",
    "remote_active_power",
    "remote_timeout_countdown",
)


class HomeAssistantControl:
    """Keeps the device on the power setpoint while control is on."""

    def __init__(
        self,
        hass: HomeAssistant,
        hub: SolakonModbusHub,
        coordinator: SolakonDataCoordinator,
    ) -> None:
        """Initialize the control, off and at 0 W."""
        self._hass = hass
        self._hub = hub
        self._coordinator = coordinator
        self.enabled = False
        self.setpoint = 0
        # Remote control still has to be switched off (a failed write)
        self._off_pending = False
        # Home Assistant stops or the entry unloads: no more writes but off
        self._released = False
        # Last timeout written, the cached poll may not show it yet
        self._last_timeout: int | None = None

    @callback
    def async_start(self) -> Callable[[], None]:
        """Check the registers after every poll; returns the function to stop."""
        return self._coordinator.async_add_listener(self._handle_update)

    @callback
    def _handle_update(self) -> None:
        if self._released or discharge_lock(self._coordinator).locked():
            # Stopping, or a write is running and the next poll checks again
            return
        if self.enabled or self._off_pending:
            self._hass.async_create_task(self._async_sync_from_poll())

    @property
    def off_pending(self) -> bool:
        """Return if remote control still has to be switched off."""
        return self._off_pending

    @callback
    def restore(
        self,
        enabled: bool | None = None,
        setpoint: float | None = None,
        off_pending: bool | None = None,
    ) -> None:
        """Take over the state from before a restart, without writing."""
        if enabled is not None:
            self.enabled = enabled
        if setpoint is not None:
            self.setpoint = clamp_setpoint(setpoint, self._hub.max_charge_power)
        if off_pending is not None:
            self._off_pending = off_pending

    async def async_enable(self) -> None:
        """Hand the battery power to Home Assistant."""
        self.enabled = True
        try:
            await self._async_sync_fresh()
        except HomeAssistantError:
            # Remote control may already be on: don't leave it behind
            self.enabled = False
            await self._async_try_off()
            raise

    async def async_disable(self) -> None:
        """Give the battery power back to the device's own work mode and plans."""
        self.enabled = False
        async with discharge_lock(self._coordinator):
            await self._async_write_off()

    async def async_release(self) -> None:
        """Switch remote control off when Home Assistant stops, keep the state.

        No poll follows, so the off write is tried a few times. After a restart
        the restored switch takes control again on the first poll.
        """
        self._released = True
        if not (self.enabled or self._off_pending):
            return
        for attempt in range(RELEASE_ATTEMPTS):
            if attempt:
                await asyncio.sleep(RELEASE_RETRY_DELAY)
            if await self._async_try_off():
                return
        _LOGGER.error(
            "Could not switch remote control off: the device stays in remote "
            "control until it restarts or Home Assistant control is switched "
            "off again"
        )

    async def async_set_setpoint(self, value: float) -> None:
        """Set the power: positive discharges, negative charges."""
        self.setpoint = clamp_setpoint(value, self._hub.max_charge_power)
        if self.enabled:
            # Checked against the device, someone may have changed the direction
            await self._async_sync_fresh()

    async def _async_sync_fresh(self) -> None:
        async with discharge_lock(self._coordinator):
            if self._released:
                return
            data = await async_fresh_data(self._coordinator)
            if data is None:
                raise HomeAssistantError("Could not read the device")
            await self._async_sync(data)

    async def _async_write_off(self) -> None:
        """Switch remote control off and check it on the device.

        Until the device reads back off, every poll tries again.
        """
        self._off_pending = True
        # A fresh read first: it reconnects a closed connection, which writes
        # don't, and shows the timeout the device holds now
        data = await async_fresh_data(self._coordinator)
        # 0 W first: if the firmware ignores the off, the device holds 0 W
        # instead of the setpoint (the timeout does not run on firmware 2.034).
        # Best effort, it must not keep the off from being written.
        try:
            await self._hub.async_write_value("remote_active_power", 0)
        except HomeAssistantError as err:
            _LOGGER.warning(f"Could not set the power to 0 W before the off: {err}")
        await self._async_write_mode(data, 0)
        data = await async_fresh_data(self._coordinator)
        remote_control = data.get("remote_control") if data else None
        if (
            not isinstance(remote_control, int)
            or register_value_to_simple_mode(remote_control) != "0"
        ):
            raise HomeAssistantError("Remote control did not switch off")
        self._off_pending = False

    async def _async_try_off(self) -> bool:
        """Switch remote control off, return if the device confirmed it."""
        try:
            async with discharge_lock(self._coordinator):
                await self._async_write_off()
        except HomeAssistantError as err:
            _LOGGER.warning(f"Could not switch remote control off: {err}")
            return False
        return True

    async def _async_write_timeout(self, data: Mapping[str, Any] | None) -> None:
        """Write a timeout that differs from what the device holds."""
        held = {data.get("remote_timeout_set") if data else None, self._last_timeout}
        timeout = next(
            t
            for t in (CONTROL_TIMEOUT, CONTROL_TIMEOUT - 1, CONTROL_TIMEOUT - 2)
            if t not in held
        )
        await self._hub.async_write_value("remote_timeout_set", timeout)
        self._last_timeout = timeout

    async def _async_write_mode(
        self, data: Mapping[str, Any] | None, value: int
    ) -> None:
        """Write the remote control register after changing the timeout."""
        await self._async_write_timeout(data)
        await asyncio.sleep(MODE_WRITE_DELAY)
        await self._hub.async_write_value("remote_control", value)

    async def _async_sync_from_poll(self) -> None:
        async with discharge_lock(self._coordinator):
            if self._released:
                return
            try:
                if self.enabled:
                    if self._needs_write(self._coordinator.data):
                        # The poll's data may be older than a write in between:
                        # decide on what the device holds now
                        data = await async_fresh_data(self._coordinator)
                        if data is not None:
                            await self._async_sync(data)
                elif self._off_pending:
                    await self._async_write_off()
            except HomeAssistantError as err:
                # Tried again on the next poll
                _LOGGER.warning(f"Could not update Home Assistant control: {err}")

    def _needs_write(self, data: Mapping[str, Any] | None) -> bool:
        """Return if _async_sync would write anything for this data."""
        if not data:
            return True
        remote_control = data.get("remote_control")
        countdown = data.get("remote_timeout_countdown")
        return (
            not isinstance(remote_control, int)
            or register_value_to_simple_mode(remote_control) != "1"
            or not isinstance(countdown, (int, float))
            or countdown < CONTROL_TIMEOUT - 1 - TIMEOUT_REFRESH_AFTER
            or data.get("remote_active_power") != self.setpoint
        )

    async def _async_sync(self, data: Mapping[str, Any]) -> None:
        """Write the registers that differ from the control state."""
        remote_control = data.get("remote_control")
        if (
            not isinstance(remote_control, int)
            or register_value_to_simple_mode(remote_control) != "1"
        ):
            # Remote control is off or in another direction (timeout, restart of
            # the device or someone else). Until the device confirms this
            # direction, any non-zero power could flow the wrong way, so the
            # power is 0 for the mode write and the setpoint follows the mode.
            _LOGGER.info("Starting remote control for Home Assistant control")
            await self._hub.async_write_value("remote_active_power", 0)
            await self._async_write_mode(data, CONTROL_REGISTER_VALUE)
            # The firmware sometimes ignores a mode write: the full setpoint only
            # once the device is in this direction, else the next poll tries again
            fresh = await async_fresh_data(self._coordinator)
            mode = fresh.get("remote_control") if fresh else None
            if not isinstance(mode, int) or register_value_to_simple_mode(mode) != "1":
                raise HomeAssistantError("Remote control did not switch on")
            # Written again in any case: the mode write may reset it
            await self._hub.async_write_value("remote_active_power", self.setpoint)
            return
        countdown = data.get("remote_timeout_countdown")
        if (
            not isinstance(countdown, (int, float))
            or countdown < CONTROL_TIMEOUT - 1 - TIMEOUT_REFRESH_AFTER
        ):
            await self._async_write_timeout(data)
        if data.get("remote_active_power") != self.setpoint:
            await self._hub.async_write_value("remote_active_power", self.setpoint)


def control_range(max_charge: int = MAX_CHARGE_POWER) -> tuple[int, int]:
    """Return the (min, max) setpoint: negative charges, positive discharges."""
    return cast(tuple[int, int], setpoint_range(CONTROL_REGISTER_VALUE, max_charge))


def clamp_setpoint(value: float, max_charge: int = MAX_CHARGE_POWER) -> int:
    """Return the setpoint within the charge and discharge limits."""
    minimum, maximum = control_range(max_charge)
    return int(max(minimum, min(maximum, round(value))))
