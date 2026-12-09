"""Sensor platform for Solakon ONE integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    PERCENTAGE,
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfReactivePower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import SolakonEntity
from .remote_control import register_value_to_mode
from .types import SolakonConfigEntry

_LOGGER = logging.getLogger(__name__)


def format_version(value: int) -> str:
    """Format a version register: high byte major, low byte minor (e.g. 2.010)."""
    return f"{value >> 8}.{value & 0xFF:03}"


# Work mode register 49203 as the Solakon ONE reads it back. Its values are one
# lower than in the Modbus protocol (FoxESS 2026-12): 0 self-consumption,
# 1 feed-in, 2 backup reserve, 7 surplus (EasyMode).
OPERATING_MODES = ["0", "1", "2", "7"]


def operating_mode(value: Any) -> str | None:
    """Map the work mode register to an option; unknown values become unknown."""
    mode = str(value)
    return mode if mode in OPERATING_MODES else None


@dataclass(frozen=True, kw_only=True)
class SolakonSensorEntityDescription(SensorEntityDescription):
    """Solakon sensor entity description."""

    data_key: str | None = None
    value_fn: Callable[[Any], Any | None] | None = None
    never_decreases: bool = False


def _meter_sensor_descriptions(
    meter: int,
) -> tuple[SolakonSensorEntityDescription, ...]:
    """Build the sensor descriptions for one meter/CT register block.

    Meter1/CT1 and Meter2/CT2 expose an identical set of registers, so both
    blocks reuse the same translation keys and differ only in the {n}
    placeholder. Every sensor built here is disabled by default: the registers
    only carry meaningful values once a meter or CT is wired up, and most
    systems run without one. The meter connection state stays enabled as a
    binary sensor so users can tell whether a meter is present at all.
    """
    n = str(meter)
    descriptions: list[SolakonSensorEntityDescription] = [
        SolakonSensorEntityDescription(
            key=f"meter{meter}_active_power",
            translation_key="meter_active_power",
            translation_placeholders={"n": n},
            state_class=SensorStateClass.MEASUREMENT,
            device_class=SensorDeviceClass.POWER,
            entity_registry_enabled_default=False,
            native_unit_of_measurement=UnitOfPower.WATT,
        ),
        SolakonSensorEntityDescription(
            key=f"meter{meter}_reactive_power",
            translation_key="meter_reactive_power",
            translation_placeholders={"n": n},
            state_class=SensorStateClass.MEASUREMENT,
            device_class=SensorDeviceClass.REACTIVE_POWER,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
            native_unit_of_measurement=UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
        ),
        SolakonSensorEntityDescription(
            key=f"meter{meter}_apparent_power",
            translation_key="meter_apparent_power",
            translation_placeholders={"n": n},
            state_class=SensorStateClass.MEASUREMENT,
            device_class=SensorDeviceClass.APPARENT_POWER,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
            native_unit_of_measurement=UnitOfApparentPower.VOLT_AMPERE,
        ),
        SolakonSensorEntityDescription(
            key=f"meter{meter}_power_factor",
            translation_key="meter_power_factor",
            translation_placeholders={"n": n},
            state_class=SensorStateClass.MEASUREMENT,
            device_class=SensorDeviceClass.POWER_FACTOR,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
        ),
        SolakonSensorEntityDescription(
            key=f"meter{meter}_frequency",
            translation_key="meter_frequency",
            translation_placeholders={"n": n},
            state_class=SensorStateClass.MEASUREMENT,
            device_class=SensorDeviceClass.FREQUENCY,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
            native_unit_of_measurement=UnitOfFrequency.HERTZ,
        ),
    ]

    # Per-phase readings are diagnostics: useful on a three-phase meter, noise
    # on a single-phase one, so they stay behind the diagnostic category.
    for phase in ("r", "s", "t"):
        placeholders = {"n": n, "phase": phase.upper()}
        descriptions.extend(
            (
                SolakonSensorEntityDescription(
                    key=f"meter{meter}_{phase}_voltage",
                    translation_key="meter_phase_voltage",
                    translation_placeholders=placeholders,
                    state_class=SensorStateClass.MEASUREMENT,
                    device_class=SensorDeviceClass.VOLTAGE,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    entity_registry_enabled_default=False,
                    native_unit_of_measurement=UnitOfElectricPotential.VOLT,
                ),
                SolakonSensorEntityDescription(
                    key=f"meter{meter}_{phase}_current",
                    translation_key="meter_phase_current",
                    translation_placeholders=placeholders,
                    state_class=SensorStateClass.MEASUREMENT,
                    device_class=SensorDeviceClass.CURRENT,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    entity_registry_enabled_default=False,
                    native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
                ),
                SolakonSensorEntityDescription(
                    key=f"meter{meter}_{phase}_active_power",
                    translation_key="meter_phase_active_power",
                    translation_placeholders=placeholders,
                    state_class=SensorStateClass.MEASUREMENT,
                    device_class=SensorDeviceClass.POWER,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    entity_registry_enabled_default=False,
                    native_unit_of_measurement=UnitOfPower.WATT,
                ),
                SolakonSensorEntityDescription(
                    key=f"meter{meter}_{phase}_reactive_power",
                    translation_key="meter_phase_reactive_power",
                    translation_placeholders=placeholders,
                    state_class=SensorStateClass.MEASUREMENT,
                    device_class=SensorDeviceClass.REACTIVE_POWER,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    entity_registry_enabled_default=False,
                    native_unit_of_measurement=UnitOfReactivePower.VOLT_AMPERE_REACTIVE,
                ),
                SolakonSensorEntityDescription(
                    key=f"meter{meter}_{phase}_apparent_power",
                    translation_key="meter_phase_apparent_power",
                    translation_placeholders=placeholders,
                    state_class=SensorStateClass.MEASUREMENT,
                    device_class=SensorDeviceClass.APPARENT_POWER,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    entity_registry_enabled_default=False,
                    native_unit_of_measurement=UnitOfApparentPower.VOLT_AMPERE,
                ),
                SolakonSensorEntityDescription(
                    key=f"meter{meter}_{phase}_power_factor",
                    translation_key="meter_phase_power_factor",
                    translation_placeholders=placeholders,
                    state_class=SensorStateClass.MEASUREMENT,
                    device_class=SensorDeviceClass.POWER_FACTOR,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    entity_registry_enabled_default=False,
                ),
            )
        )

    return tuple(descriptions)


# Sensor entity descriptions for Home Assistant
SENSOR_ENTITY_DESCRIPTIONS: tuple[SolakonSensorEntityDescription, ...] = (
    SolakonSensorEntityDescription(
        key="bms1_soh",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE,
    ),
    SolakonSensorEntityDescription(
        key="pv1_power",
        translation_key="pv_string_power",
        translation_placeholders={"n": "1"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="pv2_power",
        translation_key="pv_string_power",
        translation_placeholders={"n": "2"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="pv3_power",
        translation_key="pv_string_power",
        translation_placeholders={"n": "3"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="pv4_power",
        translation_key="pv_string_power",
        translation_placeholders={"n": "4"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="total_pv_power",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="active_power",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="max_active_power",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.POWER,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="reactive_power",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.REACTIVE_POWER,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfReactivePower.KILO_VOLT_AMPERE_REACTIVE,
    ),
    SolakonSensorEntityDescription(
        key="battery_power",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        value_fn=lambda val: -val,
    ),
    SolakonSensorEntityDescription(
        key="battery_total_charge_energy",
        never_decreases=True,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="battery_total_discharge_energy",
        never_decreases=True,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="battery_soc",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
    ),
    SolakonSensorEntityDescription(
        key="eps_power",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="pv1_voltage",
        translation_key="pv_string_voltage",
        translation_placeholders={"n": "1"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SolakonSensorEntityDescription(
        key="pv2_voltage",
        translation_key="pv_string_voltage",
        translation_placeholders={"n": "2"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SolakonSensorEntityDescription(
        key="pv3_voltage",
        translation_key="pv_string_voltage",
        translation_placeholders={"n": "3"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SolakonSensorEntityDescription(
        key="pv4_voltage",
        translation_key="pv_string_voltage",
        translation_placeholders={"n": "4"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SolakonSensorEntityDescription(
        key="grid_r_voltage",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SolakonSensorEntityDescription(
        key="battery1_voltage",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SolakonSensorEntityDescription(
        key="eps_voltage",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
    ),
    SolakonSensorEntityDescription(
        key="pv1_current",
        translation_key="pv_string_current",
        translation_placeholders={"n": "1"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.CURRENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    SolakonSensorEntityDescription(
        key="pv2_current",
        translation_key="pv_string_current",
        translation_placeholders={"n": "2"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.CURRENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    SolakonSensorEntityDescription(
        key="pv3_current",
        translation_key="pv_string_current",
        translation_placeholders={"n": "3"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.CURRENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    SolakonSensorEntityDescription(
        key="pv4_current",
        translation_key="pv_string_current",
        translation_placeholders={"n": "4"},
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.CURRENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    SolakonSensorEntityDescription(
        key="battery1_current",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.CURRENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    SolakonSensorEntityDescription(
        key="eps_current",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.CURRENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
    ),
    SolakonSensorEntityDescription(
        key="eps_frequency",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.FREQUENCY,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
    ),
    SolakonSensorEntityDescription(
        key="pv_total_energy",
        never_decreases=True,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="cumulative_generation",
        never_decreases=True,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="pv_daily_energy",
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="battery_daily_charge_energy",
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="battery_daily_discharge_energy",
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="grid_daily_export_energy",
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="grid_daily_import_energy",
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="available_import_power",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="available_export_power",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    SolakonSensorEntityDescription(
        key="daily_generation",
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="internal_temp",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    ),
    SolakonSensorEntityDescription(
        key="bms1_ambient_temp",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    ),
    SolakonSensorEntityDescription(
        key="bms1_design_energy",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        suggested_display_precision=2,
        suggested_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="bms1_max_temp",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    ),
    SolakonSensorEntityDescription(
        key="bms1_min_temp",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
    ),
    SolakonSensorEntityDescription(
        key="power_factor",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER_FACTOR,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SolakonSensorEntityDescription(
        key="inverter_r_frequency",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.FREQUENCY,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
    ),
    SolakonSensorEntityDescription(
        key="grid_total_export_energy",
        never_decreases=True,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="grid_total_import_energy",
        never_decreases=True,
        state_class=SensorStateClass.TOTAL_INCREASING,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ),
    SolakonSensorEntityDescription(
        key="grid_frequency",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.FREQUENCY,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
    ),
    SolakonSensorEntityDescription(
        key="grid_standard_code",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SolakonSensorEntityDescription(
        key="network_status",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    SolakonSensorEntityDescription(
        key="remote_control",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=register_value_to_mode,
    ),
    SolakonSensorEntityDescription(
        key="remote_timeout_countdown",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.DURATION,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=0,
    ),
    SolakonSensorEntityDescription(
        key="operating_mode",
        device_class=SensorDeviceClass.ENUM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        options=OPERATING_MODES,
        value_fn=operating_mode,
    ),
    SolakonSensorEntityDescription(
        key="pv_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=format_version,
    ),
    SolakonSensorEntityDescription(
        key="bms1_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=format_version,
    ),
    SolakonSensorEntityDescription(
        key="inverter_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=format_version,
    ),
    SolakonSensorEntityDescription(
        key="bms1_max_cell_voltage",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricPotential.MILLIVOLT,
        suggested_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
    ),
    SolakonSensorEntityDescription(
        key="bms1_min_cell_voltage",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.VOLTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfElectricPotential.MILLIVOLT,
        suggested_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=3,
    ),
    SolakonSensorEntityDescription(
        key="meter_collection_active_power",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.POWER,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfPower.WATT,
    ),
    *_meter_sensor_descriptions(1),
    *_meter_sensor_descriptions(2),
)


async def async_setup_entry(
    _: HomeAssistant,
    config_entry: SolakonConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Solakon ONE sensor entities."""
    device_info = config_entry.runtime_data.hub.device_info

    entities: list[SolakonSensor] = []
    entities.extend(
        SolakonSensor(
            config_entry,
            device_info,
            description,
        )
        for description in SENSOR_ENTITY_DESCRIPTIONS
    )
    if entities:
        async_add_entities(entities, True)


class SolakonSensor(SolakonEntity, SensorEntity):
    """Representation of a Solakon ONE sensor."""

    entity_description: SolakonSensorEntityDescription

    def __init__(
        self,
        config_entry: SolakonConfigEntry,
        device_info: dict,
        description: SolakonSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(config_entry, device_info, description.key)
        # Set entity description
        self.entity_description = description
        self._counter_last: float | None = None
        # Prioritize translation key from entity description
        if self.entity_description.translation_key is not None:
            self._attr_translation_key = self.entity_description.translation_key

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        key = (
            self.entity_description.data_key
            if self.entity_description.data_key
            else self.entity_description.key
        )

        if self.coordinator.data and key in self.coordinator.data:
            value = self.coordinator.data[key]
            if self.entity_description.value_fn and value is not None:
                value = self.entity_description.value_fn(value)
            if self._is_counter_glitch(value):
                _LOGGER.debug(
                    "Ignoring %s=%s, lower than the last value %s",
                    key,
                    value,
                    self._counter_last,
                )
            else:
                self._attr_native_value = value
        else:
            self._attr_native_value = None

        self.async_write_ha_state()

    def _is_counter_glitch(self, value: Any) -> bool:
        """Return if a lifetime counter reading is lower than the last one."""
        if not self.entity_description.never_decreases:
            return False
        if not isinstance(value, (int, float)):
            return False
        if value < 0:
            return True
        last = self._counter_last
        if last is not None and value < last:
            return True
        self._counter_last = value
        return False

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        return (
            self.coordinator.last_update_success and self._attr_native_value is not None
        )
