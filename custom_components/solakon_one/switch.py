"""Switch platform for Solakon ONE integration."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from .entity import SolakonEntity
from .types import SolakonConfigEntry

_LOGGER = logging.getLogger(__name__)

HOME_ASSISTANT_CONTROL_DESCRIPTION = SwitchEntityDescription(
    key="home_assistant_control",
)

BACKUP_OUTLET_DESCRIPTION = SwitchEntityDescription(
    key="backup_outlet",
)

# Register of the backup outlet (EPS output): 0 off, 2 EPS, 3 UPS. On the
# Solakon ONE both EPS and UPS switch over in under 10 ms, so both count as on.
BACKUP_OUTLET_REGISTER = "eps_output"
BACKUP_OUTLET_OFF = 0
BACKUP_OUTLET_ON = 2
BACKUP_OUTLET_ON_VALUES = (2, 3)


async def async_setup_entry(
    _: HomeAssistant,
    config_entry: SolakonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Solakon ONE switch entities."""
    device_info = config_entry.runtime_data.hub.device_info
    async_add_entities(
        [
            HomeAssistantControlSwitch(
                config_entry,
                device_info,
                HOME_ASSISTANT_CONTROL_DESCRIPTION,
            )
        ]
    )
    async_add_entities(
        [BackupOutletSwitch(config_entry, device_info, BACKUP_OUTLET_DESCRIPTION)],
        True,
    )


@dataclass
class ControlStoredData(ExtraStoredData):
    """The control state, kept apart from the entity state.

    The entity state can be saved as unavailable, and a failed off write from a
    running Home Assistant has to be tried again after a restart.
    """

    enabled: bool
    off_pending: bool

    def as_dict(self) -> dict[str, Any]:
        """Return the data to store."""
        return {"enabled": self.enabled, "off_pending": self.off_pending}


class HomeAssistantControlSwitch(SolakonEntity, SwitchEntity, RestoreEntity):
    """Hands the battery power to Home Assistant while on.

    Off: the device follows its own work mode and energy plans (Solakon app).
    On: it follows the battery power setpoint of this integration.
    """

    def __init__(
        self,
        config_entry: SolakonConfigEntry,
        device_info: dict,
        description: SwitchEntityDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(config_entry, device_info, description.key)
        self.entity_description = description
        self._control = config_entry.runtime_data.control

    async def async_added_to_hass(self) -> None:
        """Restore the state from before the restart and follow the control."""
        await super().async_added_to_hass()
        if (extra := await self.async_get_last_extra_data()) is not None:
            stored = extra.as_dict()
            self._control.restore(
                enabled=bool(stored.get("enabled", False)),
                off_pending=bool(stored.get("off_pending", False)),
            )
        elif (last := await self.async_get_last_state()) is not None:
            self._control.restore(enabled=last.state == STATE_ON)

    @property
    def available(self) -> bool:
        """Return True: the switch state lives in Home Assistant, not on the device."""
        return True

    @property
    def extra_restore_state_data(self) -> ControlStoredData:
        """Store the control state, so a restart doesn't forget it."""
        return ControlStoredData(self._control.enabled, self._control.off_pending)

    @property
    def is_on(self) -> bool:
        """Return if Home Assistant controls the battery power."""
        return self._control.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Hand the battery power to Home Assistant."""
        try:
            await self._control.async_enable()
        finally:
            self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Give the battery power back to the device."""
        try:
            await self._control.async_disable()
        finally:
            self.async_write_ha_state()


class BackupOutletSwitch(SolakonEntity, SwitchEntity):
    """Turns the backup outlet (EPS output) of the Solakon ONE on and off.

    On writes EPS, off disables the outlet. UPS, set elsewhere (e.g. in the
    Solakon app), counts as on.
    """

    def __init__(
        self,
        config_entry: SolakonConfigEntry,
        device_info: dict,
        description: SwitchEntityDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(config_entry, device_info, description.key)
        self.entity_description = description

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        value = (self.coordinator.data or {}).get(BACKUP_OUTLET_REGISTER)
        if value == BACKUP_OUTLET_OFF:
            self._attr_is_on = False
        elif value in BACKUP_OUTLET_ON_VALUES:
            self._attr_is_on = True
        else:
            if value is not None:
                _LOGGER.warning(f"Unknown value {value} for {BACKUP_OUTLET_REGISTER}")
            self._attr_is_on = None
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.last_update_success and self.is_on is not None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the backup outlet on (EPS)."""
        await self._async_write(BACKUP_OUTLET_ON)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the backup outlet off."""
        await self._async_write(BACKUP_OUTLET_OFF)

    async def _async_write(self, value: int) -> None:
        """Write the register, raise if the device did not take it."""
        _LOGGER.info(f"Setting {BACKUP_OUTLET_REGISTER} to {value}")
        await self._config_entry.runtime_data.hub.async_write_value(
            BACKUP_OUTLET_REGISTER, value
        )

        # Update the state immediately (optimistic update)
        self._attr_is_on = value in BACKUP_OUTLET_ON_VALUES
        self.async_write_ha_state()
        # Request coordinator to refresh data to confirm the change
        await self.coordinator.async_request_refresh()
