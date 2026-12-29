"""Number platform for Solakon ONE integration."""

from __future__ import annotations

import logging
from dataclasses import replace

from homeassistant.components.number import (
    NumberEntity,
    NumberMode,
    NumberDeviceClass,
    NumberEntityDescription,
    RestoreNumber,
)
from homeassistant.const import (
    EntityCategory,
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import REGISTERS
from .control import control_range
from .entity import SolakonEntity
from .models import MAX_CHARGE_POWER
from .power_limit import (
    MAX_DISCHARGE_POWER,
    REMOTE_POWER_KEY,
    async_validate_power,
    discharge_lock,
)
from .types import SolakonConfigEntry

_LOGGER = logging.getLogger(__name__)

# Number entity descriptions for Home Assistant
NUMBER_ENTITY_DESCRIPTIONS: tuple[NumberEntityDescription, ...] = (
    NumberEntityDescription(
        key="minimum_soc",
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=PERCENTAGE,
        native_min_value=10,
        native_max_value=100,
        native_step=1,
    ),
    NumberEntityDescription(
        key="maximum_soc",
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=PERCENTAGE,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
    ),
    NumberEntityDescription(
        key="minimum_soc_ongrid",
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=PERCENTAGE,
        native_min_value=10,
        native_max_value=100,
        native_step=1,
    ),
    NumberEntityDescription(
        key="battery_max_charge_current",
        mode=NumberMode.BOX,
        device_class=NumberDeviceClass.CURRENT,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        native_min_value=0,
        native_max_value=40,
        native_step=1,
        entity_registry_enabled_default=False,
    ),
    NumberEntityDescription(
        key="battery_max_discharge_current",
        mode=NumberMode.BOX,
        device_class=NumberDeviceClass.CURRENT,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        native_min_value=0,
        native_max_value=40,
        native_step=1,
        entity_registry_enabled_default=False,
    ),
    NumberEntityDescription(
        key="grid_export_power_limit",
        mode=NumberMode.BOX,
        device_class=NumberDeviceClass.POWER,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfPower.WATT,
        native_min_value=0,
        native_max_value=MAX_DISCHARGE_POWER,
        native_step=10,
    ),
    # Raw remote control registers for own automations, hidden by default.
    # The home_assistant_control switch and the battery power setpoint do the
    # same without them.
    NumberEntityDescription(
        key="remote_active_power",
        mode=NumberMode.BOX,
        device_class=NumberDeviceClass.POWER,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfPower.WATT,
        # The sign that discharges depends on the mode, see power_limit
        native_min_value=-MAX_CHARGE_POWER,
        native_max_value=MAX_CHARGE_POWER,
        native_step=10,
        entity_registry_enabled_default=False,
    ),
    NumberEntityDescription(
        key="remote_timeout_set",
        mode=NumberMode.BOX,
        device_class=NumberDeviceClass.DURATION,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        native_min_value=0,
        native_max_value=0xFFFF,
        native_step=1,
        entity_registry_enabled_default=False,
    ),
)

CONTROL_POWER_NUMBER_ENTITY_DESCRIPTION = NumberEntityDescription(
    key="control_power",
    mode=NumberMode.SLIDER,
    device_class=NumberDeviceClass.POWER,
    native_unit_of_measurement=UnitOfPower.WATT,
    native_min_value=control_range()[0],  # charging
    native_max_value=control_range()[1],  # discharging
    native_step=10,
)


def description_for_model(
    description: NumberEntityDescription, max_charge: int
) -> NumberEntityDescription:
    """Return the description with the charge power of the connected model."""
    if description.key == REMOTE_POWER_KEY:
        return replace(
            description, native_min_value=-max_charge, native_max_value=max_charge
        )
    if description.key == CONTROL_POWER_NUMBER_ENTITY_DESCRIPTION.key:
        return replace(description, native_min_value=control_range(max_charge)[0])
    return description


async def async_setup_entry(
    _: HomeAssistant,
    config_entry: SolakonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Solakon ONE number entities."""
    hub = config_entry.runtime_data.hub
    device_info = hub.device_info

    entities: list[NumberEntity] = []
    entities.extend(
        SolakonNumber(
            config_entry,
            device_info,
            description_for_model(description, hub.max_charge_power),
        )
        for description in NUMBER_ENTITY_DESCRIPTIONS
        # Only create number entities for registers that exist and have rw flag
        if description.key in REGISTERS and REGISTERS[description.key].get("rw", False)
    )
    entities.append(
        ControlPowerNumber(
            config_entry,
            device_info,
            description_for_model(
                CONTROL_POWER_NUMBER_ENTITY_DESCRIPTION, hub.max_charge_power
            ),
        )
    )
    if entities:
        async_add_entities(entities, True)


class SolakonNumber(SolakonEntity, NumberEntity):
    """Representation of a Solakon ONE number entity."""

    def __init__(
        self,
        config_entry: SolakonConfigEntry,
        device_info: dict,
        description: NumberEntityDescription,
    ) -> None:
        """Initialize the number entity."""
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
            value = self.coordinator.data[self.entity_description.key]

            # Value is already processed by modbus.py (scaled and converted)
            if isinstance(value, (int, float)):
                self._attr_native_value = float(value)
                _LOGGER.debug(
                    f"{self.entity_description.key}: Read value = {self._attr_native_value}"
                )
            else:
                _LOGGER.warning(
                    f"Invalid value type for {self.entity_description.key}: {type(value)}"
                )
                self._attr_native_value = None  # type: ignore[assignment]
        else:
            self._attr_native_value = None  # type: ignore[assignment]

        self.async_write_ha_state()

    async def async_set_native_value(self, value: float) -> None:
        """Update the current value."""
        async with discharge_lock(self.coordinator):
            await self._async_write_native_value(value)

    async def _async_write_native_value(self, value: float) -> None:
        """Write the value to the device if the discharge limit allows it."""
        await async_validate_power(
            self.coordinator,
            self.entity_description.key,
            value,
            self._config_entry.runtime_data.hub.max_charge_power,
        )

        _LOGGER.info(f"Setting {self.entity_description.key} to {value}")
        await self._config_entry.runtime_data.hub.async_write_value(
            self.entity_description.key, value
        )

        # Update the state immediately (optimistic update)
        self._attr_native_value = float(value)
        self.async_write_ha_state()
        # Request coordinator to refresh data to confirm the change
        await self.coordinator.async_request_refresh()

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return self.coordinator.last_update_success and self.native_value is not None


class ControlPowerNumber(SolakonEntity, RestoreNumber):
    """Battery power while Home Assistant controls the device.

    Positive values discharge, negative values charge. The
    value is kept while control is off and applied as soon as the
    home_assistant_control switch is turned on.
    """

    def __init__(
        self,
        config_entry: SolakonConfigEntry,
        device_info: dict,
        description: NumberEntityDescription,
    ) -> None:
        """Initialize the battery power setpoint."""
        super().__init__(config_entry, device_info, description.key)
        self.entity_description = description
        self._control = config_entry.runtime_data.control

    async def async_added_to_hass(self) -> None:
        """Restore the setpoint from before the restart and follow the control."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_number_data()) is not None and (
            last.native_value is not None
        ):
            self._control.restore(setpoint=last.native_value)

    @property
    def native_value(self) -> float:
        """Return the setpoint."""
        return float(self._control.setpoint)

    async def async_set_native_value(self, value: float) -> None:
        """Set the battery power."""
        try:
            await self._control.async_set_setpoint(value)
        finally:
            self.async_write_ha_state()
