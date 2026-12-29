"""Power limits for Solakon ONE integration.

Setpoints are limited to what the device can do: MAX_DISCHARGE_POWER when
discharging, the rated charge power of the model when charging. The remote power setpoint is the
total AC output, grid plug and backup outlet together, so it is not limited to
the 800 W grid feed-in (see backup_outlet_notice).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any, Protocol, cast
from weakref import WeakKeyDictionary

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DOMAIN, REGISTERS
from .models import MAX_CHARGE_POWER
from .remote_control import RemoteControlDirection, decode_remote_control

_LOGGER = logging.getLogger(__name__)

MAX_DISCHARGE_POWER = 1200  # W

# Setpoint that is used as the power command while remote control is active
REMOTE_POWER_KEY = "remote_active_power"

_LOCKS: WeakKeyDictionary[DataUpdateCoordinator, asyncio.Lock] = WeakKeyDictionary()


def discharge_lock(coordinator: DataUpdateCoordinator) -> asyncio.Lock:
    """Return the lock that serializes mode and power setpoint writes of a device.

    Checking the limit and writing the register must not interleave with another
    write, otherwise a mode switch and a setpoint change can pass each other.
    """
    return _LOCKS.setdefault(coordinator, asyncio.Lock())


async def async_fresh_data(
    coordinator: DataUpdateCoordinator,
) -> Mapping[str, Any] | None:
    """Read the device now and return the data, None if the read failed.

    coordinator.data can't be used for the limit: async_request_refresh is
    debounced, so after a write it may hold outdated values for a whole scan interval.
    """
    await coordinator.async_refresh()
    if not coordinator.last_update_success:
        return None
    return coordinator.data


class RegisterWriter(Protocol):
    """Part of the modbus hub that is needed to write a setpoint."""

    async def async_write_registers(self, address: int, values: list[int]) -> bool:
        """Write multiple registers."""


def setpoint_range(
    remote_control_value: object, max_charge: int = MAX_CHARGE_POWER
) -> tuple[int, int] | None:
    """Return the allowed (min, max) of remote_active_power for a remote control value.

    Bit 1 of the remote control register only decides which sign discharges
    (2026-12): with bit 1 = 0 positive values discharge and negative ones
    charge, with bit 1 = 1 the other way round. The discharging side is limited
    to MAX_DISCHARGE_POWER, the charging side to max_charge. An unknown
    value limits both sides, None means remote control is off.
    """
    if not isinstance(remote_control_value, (int, float)):
        return (-MAX_DISCHARGE_POWER, MAX_DISCHARGE_POWER)
    enabled, direction, _ = decode_remote_control(int(remote_control_value))
    if not enabled:
        return None
    if direction == RemoteControlDirection.GENERATION:
        return (-max_charge, MAX_DISCHARGE_POWER)
    return (-MAX_DISCHARGE_POWER, max_charge)


def power_range(
    key: str, remote_control_value: object, max_charge: int = MAX_CHARGE_POWER
) -> tuple[int, int] | None:
    """Return the allowed (min, max) for a power setpoint, None if it is not limited."""
    if key == "grid_export_power_limit":
        return (0, MAX_DISCHARGE_POWER)
    if key == REMOTE_POWER_KEY:
        return setpoint_range(remote_control_value, max_charge)
    return None


def validate_power(
    key: str,
    value: float,
    remote_control_value: object,
    max_charge: int = MAX_CHARGE_POWER,
) -> None:
    """Raise if the value would allow more than the discharge limit."""
    limits = power_range(key, remote_control_value, max_charge)
    if limits is None or limits[0] <= value <= limits[1]:
        return
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="discharge_power_limit_exceeded",
        translation_placeholders={
            "value": f"{value:g}",
            "min": str(limits[0]),
            "max": str(limits[1]),
        },
    )


async def async_validate_power(
    coordinator: DataUpdateCoordinator,
    key: str,
    value: float,
    max_charge: int = MAX_CHARGE_POWER,
) -> None:
    """Raise if the value would allow more than the discharge limit on the device."""
    limits = power_range(key, None)
    if limits is None or limits[0] <= value <= limits[1]:
        # Allowed in every mode
        return
    data = await async_fresh_data(coordinator)
    validate_power(key, value, data.get("remote_control") if data else None, max_charge)


def i32_to_words(value: int) -> list[int]:
    """Split a signed 32-bit value into high and low word (big-endian)."""
    raw = value & 0xFFFFFFFF
    return [(raw >> 16) & 0xFFFF, raw & 0xFFFF]


async def async_cap_remote_power(
    hub: RegisterWriter,
    data: Mapping[str, Any] | None,
    remote_control_value: int,
    max_charge: int = MAX_CHARGE_POWER,
) -> None:
    """Bring the remote power setpoint into the range of a remote control value.

    Has to run before the value is written to the remote control register,
    because the setpoint may still hold more than the limit from the other
    direction. The data has to come from async_fresh_data.
    """
    limits = setpoint_range(remote_control_value, max_charge)
    if limits is None:
        return
    key = REMOTE_POWER_KEY
    value = data.get(key) if data else None
    if not isinstance(value, (int, float)):
        # Without the current setpoint a discharge above the limit can't be ruled out
        _LOGGER.warning(
            f"Discharge was not enabled because {key} could not be read from the device"
        )
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="discharge_setpoint_unknown",
            translation_placeholders={"key": key},
        )

    capped = max(limits[0], min(limits[1], int(value)))
    if capped == int(value):
        return

    _LOGGER.info(f"Limiting {key} from {value} to {capped} before discharge is enabled")
    address = cast(int, REGISTERS[key]["address"])
    if not await hub.async_write_registers(address, i32_to_words(capped)):
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="discharge_setpoint_write_failed",
            translation_placeholders={"key": key, "max": str(MAX_DISCHARGE_POWER)},
        )
