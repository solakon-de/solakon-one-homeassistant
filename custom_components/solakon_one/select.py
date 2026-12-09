"""Select platform for Solakon ONE integration."""

from __future__ import annotations

import logging

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import REGISTERS
from .entity import SolakonEntity
from .power_limit import (
    async_cap_remote_power,
    async_fresh_data,
    discharge_lock,
)
from .remote_control import SIMPLE_MODES, register_value_to_simple_mode
from .types import SolakonConfigEntry

_LOGGER = logging.getLogger(__name__)

# Select entity definitions for Home Assistant
SELECT_ENTITY_DESCRIPTIONS: tuple[SelectEntityDescription, ...] = (
    SelectEntityDescription(
        key="eps_output",
        options=[
            "0",  # Disable
            "2",  # EPS Mode
            "3",  # UPS Mode
        ],
    ),
)

# Raw remote control register for own automations, hidden by default. The
# Solakon ONE ignores the controlled target, so only the direction is offered:
# "1" positive power discharges, "3" positive power charges.
REMOTE_CONTROL_MODE_SELECT_ENTITY_DESCRIPTION = SelectEntityDescription(
    key="remote_control_mode",
    entity_category=EntityCategory.CONFIG,
    entity_registry_enabled_default=False,
    options=list(SIMPLE_MODES),
)


async def async_setup_entry(
    _: HomeAssistant,
    config_entry: SolakonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Solakon ONE select entities."""
    device_info = config_entry.runtime_data.hub.device_info

    entities: list[SelectEntity] = []
    entities.extend(
        SolakonSelect(
            config_entry,
            device_info,
            description,
        )
        for description in SELECT_ENTITY_DESCRIPTIONS
        # Only create select entities for registers that exist and have rw flag
        if description.key in REGISTERS and REGISTERS[description.key].get("rw", False)
    )
    # Special handling for remote_control_mode (virtual entity)
    entities.append(
        RemoteControlModeSelect(
            config_entry,
            device_info,
            REMOTE_CONTROL_MODE_SELECT_ENTITY_DESCRIPTION,
        )
    )
    if entities:
        async_add_entities(entities, True)


class SolakonSelect(SolakonEntity, SelectEntity):
    """Representation of a Solakon ONE select entity."""

    def __init__(
        self,
        config_entry: SolakonConfigEntry,
        device_info: dict,
        description: SelectEntityDescription,
    ) -> None:
        """Initialize the select entity."""
        super().__init__(config_entry, device_info, description.key)
        # Set entity description
        self.entity_description = description

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        if (
            self.coordinator.data
            and self.entity_description.key in self.coordinator.data
        ):
            raw_value = self.coordinator.data[self.entity_description.key]

            # raw_value is already processed by modbus.py (scaled if needed)
            # For selects, it should be an integer
            if isinstance(raw_value, (int, float)):
                str_value = f"{int(raw_value)}"

                # Convert numeric value to string option
                if str_value in self.options:
                    self._attr_current_option = str_value
                    _LOGGER.debug(
                        f"{self.entity_description.key}: raw_value={raw_value}, mapped to '{self._attr_current_option}'"
                    )
                else:
                    _LOGGER.warning(
                        f"Unknown value {str_value} for {self.entity_description.key}. Valid options: {self.options}"
                    )
                    self._attr_current_option = None  # type: ignore[assignment]
            else:
                _LOGGER.warning(
                    f"Invalid value type for {self.entity_description.key}: {type(raw_value)}"
                )
                self._attr_current_option = None  # type: ignore[assignment]
        else:
            self._attr_current_option = None  # type: ignore[assignment]

        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        if option not in self.options:
            _LOGGER.error(
                f"Invalid option '{option}' for {self.entity_description.key}. Valid options: {self.options}"
            )
            return

        _LOGGER.info(f"Setting {self.entity_description.key} to '{option}'")
        await self._config_entry.runtime_data.hub.async_write_value(
            self.entity_description.key, int(option)
        )

        # Update the state immediately (optimistic update)
        self._attr_current_option = option
        self.async_write_ha_state()
        # Request coordinator to refresh data to confirm the change
        await self.coordinator.async_request_refresh()

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.last_update_success and self.current_option is not None


class RemoteControlModeSelect(SolakonEntity, SelectEntity):
    """Select entity for the remote control register 46001.

    The options are the register values for off and the two directions; other
    values the device holds are shown as the direction they act as.
    """

    def __init__(
        self,
        config_entry: SolakonConfigEntry,
        device_info: dict,
        description: SelectEntityDescription,
    ) -> None:
        """Initialize the remote control mode select entity."""
        super().__init__(config_entry, device_info, description.key)
        self._register_key = "remote_control"
        # Set entity description
        self.entity_description = description

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        if self.coordinator.data and self._register_key in self.coordinator.data:
            raw_value = self.coordinator.data[self._register_key]

            if isinstance(raw_value, (int, float)):
                register_value = int(raw_value)
                self._attr_current_option = register_value_to_simple_mode(
                    register_value
                )
                _LOGGER.debug(
                    f"Remote control mode: register={register_value:#06x}, option='{self._attr_current_option}'"
                )
            else:
                _LOGGER.warning(
                    f"Invalid value type for remote_control: {type(raw_value)}"
                )
                self._attr_current_option = None  # type: ignore[assignment]
        else:
            self._attr_current_option = None  # type: ignore[assignment]

        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        async with discharge_lock(self.coordinator):
            await self._async_write_option(option)

    async def _async_write_option(self, option: str) -> None:
        """Write the option to the device, limited to the discharge power limit."""
        if option not in self.options:
            _LOGGER.error(
                f"Invalid option '{option}' for remote_control_mode. Valid options: {self.options}"
            )
            return

        # The options are the register values: on, with the direction in bit 1
        register_value = int(option)

        # The power setpoint may hold more than the limit of the new direction
        await async_cap_remote_power(
            self._config_entry.runtime_data.hub,
            await async_fresh_data(self.coordinator),
            register_value,
        )

        _LOGGER.info(
            f"Setting remote_control_mode to '{option}' (register value={register_value:#06x})"
        )
        await self._config_entry.runtime_data.hub.async_write_value(
            self._register_key, register_value
        )

        # Update the state immediately (optimistic update)
        self._attr_current_option = option
        self.async_write_ha_state()
        # Request coordinator to refresh data to confirm the change
        await self.coordinator.async_request_refresh()

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.last_update_success and self.current_option is not None
