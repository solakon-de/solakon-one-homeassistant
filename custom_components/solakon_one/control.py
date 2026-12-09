"""Home Assistant control of the Solakon ONE's battery power.

While control is on, Home Assistant holds the device in remote control with a
power setpoint: positive values discharge, negative values charge.

The device needs three registers for that: remote control (46001), the
timeout (46002) and the power (46003). The timeout counts down and switches
remote control off at 0, which also clears 46001 and 46003; only writing 46002
restarts it. None of them survives a restart of the device (FoxESS 2026-12).

So on every poll the registers are checked and written again where they
differ. A short timeout is meant to make the device fall back to its own work
mode and energy plans soon after Home Assistant stops refreshing it, but on
inverter firmware 2.034 the countdown does not run (tested 2026-12-09), so
remote control is also switched off when Home Assistant stops or the config
entry is unloaded.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any, cast

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .coordinator import SolakonDataCoordinator
from .modbus import SolakonModbusHub
from .power_limit import async_fresh_data, discharge_lock, setpoint_range
from .remote_control import register_value_to_simple_mode

_LOGGER = logging.getLogger(__name__)

# Remote control on, positive power = discharge (bit 1 = 0)
CONTROL_REGISTER_VALUE = 1
# Setpoint limits in that direction: charge down to -1200 W, discharge up to 800 W
SETPOINT_MIN, SETPOINT_MAX = cast(
    tuple[int, int], setpoint_range(CONTROL_REGISTER_VALUE)
)
# Seconds until the device takes over again when Home Assistant stops
CONTROL_TIMEOUT = 600
# The timeout is written again once it has counted down by this many seconds
TIMEOUT_REFRESH_AFTER = 60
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

    @callback
    def async_start(self) -> Callable[[], None]:
        """Check the registers after every poll; returns the function to stop."""
        return self._coordinator.async_add_listener(self._handle_update)

    @callback
    def _handle_update(self) -> None:
        if not self.enabled or discharge_lock(self._coordinator).locked():
            # Off, or a write is running and the next poll checks again
            return
        self._hass.async_create_task(self._async_sync_from_poll())

    @callback
    def restore(
        self, enabled: bool | None = None, setpoint: float | None = None
    ) -> None:
        """Take over the state from before a restart, without writing."""
        if enabled is not None:
            self.enabled = enabled
        if setpoint is not None:
            self.setpoint = clamp_setpoint(setpoint)

    async def async_enable(self) -> None:
        """Hand the battery power to Home Assistant."""
        self.enabled = True
        try:
            async with discharge_lock(self._coordinator):
                data = await async_fresh_data(self._coordinator)
                if data is None:
                    raise HomeAssistantError("Could not read the device")
                await self._async_sync(data)
        except HomeAssistantError:
            self.enabled = False
            raise

    async def async_disable(self) -> None:
        """Give the battery power back to the device's own work mode and plans."""
        self.enabled = False
        await self._async_write_off()

    async def async_release(self) -> None:
        """Switch remote control off when Home Assistant stops, keep the state.

        After a restart the restored switch takes control again on the first poll.
        """
        if not self.enabled:
            return
        try:
            await self._async_write_off()
        except HomeAssistantError as err:
            _LOGGER.warning(f"Could not switch remote control off: {err}")

    async def async_set_setpoint(self, value: float) -> None:
        """Set the power: positive discharges, negative charges."""
        self.setpoint = clamp_setpoint(value)
        if not self.enabled:
            return
        async with discharge_lock(self._coordinator):
            await self._hub.async_write_value("remote_active_power", self.setpoint)

    async def _async_write_off(self) -> None:
        async with discharge_lock(self._coordinator):
            await self._hub.async_write_value("remote_control", 0)

    async def _async_sync_from_poll(self) -> None:
        async with discharge_lock(self._coordinator):
            if not self.enabled or self._coordinator.data is None:
                return
            try:
                await self._async_sync(self._coordinator.data)
            except HomeAssistantError as err:
                # Tried again on the next poll
                _LOGGER.warning(f"Could not keep Home Assistant control active: {err}")

    async def _async_sync(self, data: Mapping[str, Any]) -> None:
        """Write the registers that differ from the control state."""
        remote_control = data.get("remote_control")
        if (
            not isinstance(remote_control, int)
            or register_value_to_simple_mode(remote_control) != "1"
        ):
            # Remote control is off (timeout, restart of the device or someone
            # else): the power first, so the mode never starts with an old value
            # above the limit, and again after the mode, which may reset it.
            _LOGGER.info("Starting remote control for Home Assistant control")
            await self._hub.async_write_value("remote_active_power", self.setpoint)
            await self._hub.async_write_value("remote_timeout_set", CONTROL_TIMEOUT)
            await self._hub.async_write_value("remote_control", CONTROL_REGISTER_VALUE)
            await self._hub.async_write_value("remote_active_power", self.setpoint)
            return
        countdown = data.get("remote_timeout_countdown")
        if (
            not isinstance(countdown, (int, float))
            or countdown < CONTROL_TIMEOUT - TIMEOUT_REFRESH_AFTER
        ):
            await self._hub.async_write_value("remote_timeout_set", CONTROL_TIMEOUT)
        if data.get("remote_active_power") != self.setpoint:
            await self._hub.async_write_value("remote_active_power", self.setpoint)


def clamp_setpoint(value: float) -> int:
    """Return the setpoint within the charge and discharge limits."""
    return int(max(SETPOINT_MIN, min(SETPOINT_MAX, round(value))))
