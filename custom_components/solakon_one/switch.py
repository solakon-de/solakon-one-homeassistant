"""Switch platform for Solakon ONE integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from .entity import SolakonEntity
from .types import SolakonConfigEntry

HOME_ASSISTANT_CONTROL_DESCRIPTION = SwitchEntityDescription(
    key="home_assistant_control",
)


async def async_setup_entry(
    _: HomeAssistant,
    config_entry: SolakonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Solakon ONE switch entities."""
    async_add_entities(
        [
            HomeAssistantControlSwitch(
                config_entry,
                config_entry.runtime_data.hub.device_info,
                HOME_ASSISTANT_CONTROL_DESCRIPTION,
            )
        ]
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
