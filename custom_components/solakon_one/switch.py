"""Switch platform for Solakon ONE integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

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
        if (last := await self.async_get_last_state()) is not None:
            self._control.restore(enabled=last.state == STATE_ON)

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
