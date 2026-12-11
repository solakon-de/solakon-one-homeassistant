"""Tests for the device info, the entity names and categories and the README dashboard."""

import json
import re
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import EntityCategory
from homeassistant.helpers.entity import EntityDescription
from homeassistant.util import slugify

from custom_components.solakon_one import RETIRED_ENTITIES
from custom_components.solakon_one.binary_sensor import (
    BINARY_SENSOR_ENTITY_DESCRIPTIONS,
    SolakonBinarySensor,
)
from custom_components.solakon_one.const import DOMAIN
from custom_components.solakon_one.number import (
    CONTROL_POWER_NUMBER_ENTITY_DESCRIPTION,
    NUMBER_ENTITY_DESCRIPTIONS,
    SolakonNumber,
)
from custom_components.solakon_one.select import (
    REMOTE_CONTROL_MODE_SELECT_ENTITY_DESCRIPTION,
)
from custom_components.solakon_one.sensor import (
    SENSOR_ENTITY_DESCRIPTIONS,
    SolakonSensor,
)
from custom_components.solakon_one.switch import (
    BACKUP_OUTLET_DESCRIPTION,
    HOME_ASSISTANT_CONTROL_DESCRIPTION,
    BackupOutletSwitch,
)

ROOT = Path(__file__).parents[1]
LANGUAGES = ("en", "de")

ALL_DESCRIPTIONS: dict[str, tuple[EntityDescription, ...]] = {
    "sensor": SENSOR_ENTITY_DESCRIPTIONS,
    "binary_sensor": BINARY_SENSOR_ENTITY_DESCRIPTIONS,
    "number": (*NUMBER_ENTITY_DESCRIPTIONS, CONTROL_POWER_NUMBER_ENTITY_DESCRIPTION),
    "select": (REMOTE_CONTROL_MODE_SELECT_ENTITY_DESCRIPTION,),
    "switch": (HOME_ASSISTANT_CONTROL_DESCRIPTION, BACKUP_OUTLET_DESCRIPTION),
}

# Named by Home Assistant after the device class: "Charging"
NAMED_BY_DEVICE_CLASS = {"battery_charging"}

DEVICE_INFO = {"model": "SOLAKON ONE", "serial_number": "SN1", "version": "1.0"}


def translations(language: str) -> dict[str, Any]:
    path = ROOT / "custom_components/solakon_one/translations" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def icons() -> dict[str, Any]:
    path = ROOT / "custom_components/solakon_one/icons.json"
    return json.loads(path.read_text(encoding="utf-8"))


def description(platform: str, key: str) -> Any:
    return next(d for d in ALL_DESCRIPTIONS[platform] if d.key == key)


def make_entry() -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "entry"
    entry.data = {}
    return entry


@pytest.mark.parametrize(
    "make",
    [
        lambda e: SolakonSensor(e, DEVICE_INFO, description("sensor", "battery_soc")),
        lambda e: SolakonBinarySensor(
            e, DEVICE_INFO, description("binary_sensor", "grid_status")
        ),
        lambda e: SolakonNumber(e, DEVICE_INFO, description("number", "minimum_soc")),
        lambda e: BackupOutletSwitch(e, DEVICE_INFO, BACKUP_OUTLET_DESCRIPTION),
    ],
)
def test_all_entities_are_on_the_one_device(make) -> None:
    """All entities share the one device and its details."""
    entity = make(make_entry())

    assert entity.device_info is not None
    assert dict(entity.device_info) == {
        "identifiers": {(DOMAIN, "entry")},
        "name": "Solakon ONE",
        "manufacturer": "Solakon",
        "model": "ONE",
        "model_id": "SOLAKON ONE",
        "sw_version": "1.0",
        "serial_number": "SN1",
        "configuration_url": "https://app.solakon.de/all-in-one-settings/SN1",
    }
    assert entity.unique_id == f"entry_{entity.entity_description.key}"


def test_backup_outlet_select_is_retired() -> None:
    """EPS and UPS work the same, so the switch replaces the select."""
    assert ("select", "eps_output") in RETIRED_ENTITIES
    assert all(d.key != "eps_output" for d in ALL_DESCRIPTIONS["select"])
    assert "eps_output" not in icons()["entity"]["select"]
    assert icons()["entity"]["switch"]["backup_outlet"]["default"]


@pytest.mark.parametrize(
    ("language", "name"), [("en", "Backup outlet"), ("de", "Notstrom-Steckdose")]
)
def test_backup_outlet_names(language: str, name: str) -> None:
    entity = translations(language)["entity"]

    assert entity["switch"]["backup_outlet"]["name"] == name
    assert "eps_output" not in entity["select"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_entity_has_a_name(language: str) -> None:
    entity = translations(language)["entity"]

    for platform, descriptions in ALL_DESCRIPTIONS.items():
        for d in descriptions:
            if d.key in NAMED_BY_DEVICE_CLASS:
                assert d.device_class is not None
            else:
                assert entity[platform][d.translation_key or d.key]["name"], d.key
    assert "device" not in translations(language)


# Values a normal user looks at; everything else is a diagnostic
USER_SENSOR_DEVICE_CLASSES = {
    SensorDeviceClass.POWER,
    SensorDeviceClass.ENERGY,
    SensorDeviceClass.BATTERY,
}
DIAGNOSTIC_SENSOR_DEVICE_CLASSES = {
    SensorDeviceClass.VOLTAGE,
    SensorDeviceClass.CURRENT,
    SensorDeviceClass.FREQUENCY,
    SensorDeviceClass.TEMPERATURE,
    SensorDeviceClass.POWER_FACTOR,
    SensorDeviceClass.REACTIVE_POWER,
    SensorDeviceClass.APPARENT_POWER,
}


def test_only_power_energy_and_state_of_charge_are_sensors() -> None:
    for d in SENSOR_ENTITY_DESCRIPTIONS:
        if d.device_class in DIAGNOSTIC_SENSOR_DEVICE_CLASSES:
            assert d.entity_category == EntityCategory.DIAGNOSTIC, d.key
        if d.entity_category is None:
            assert d.device_class in USER_SENSOR_DEVICE_CLASSES, d.key


@pytest.mark.parametrize(
    "key",
    [
        "battery_soc",
        "battery_power",
        "total_pv_power",
        "active_power",
        "eps_power",
        "battery_total_charge_energy",
        "pv_total_energy",
        "grid_total_export_energy",
    ],
)
def test_main_values_stay_sensors(key: str) -> None:
    assert description("sensor", key).entity_category is None


def fresh_entity_ids(language: str) -> dict[str, EntityDescription]:
    """Entity IDs of a new installation of a device named "Solakon ONE".

    Home Assistant builds them from the device name and the entity name.
    """
    entity = translations(language)["entity"]
    ids: dict[str, EntityDescription] = {}
    for platform, descriptions in ALL_DESCRIPTIONS.items():
        for d in descriptions:
            if d.key in NAMED_BY_DEVICE_CLASS:
                continue
            text = entity[platform][d.translation_key or d.key]["name"]
            name = f"Solakon ONE {text.format(**(d.translation_placeholders or {}))}"
            ids[f"{platform}.{slugify(name)}"] = d
    return ids


ENTITY_ID = re.compile(
    r"\b(?:sensor|binary_sensor|switch|number|select)\.solakon_one\w*"
)


def readme_section(heading: str) -> str:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index(f"## {heading}\n")
    return readme[start : readme.index("\n## ", start)]


def test_dashboard_uses_the_ids_of_a_new_installation() -> None:
    section = readme_section("Ready-Made Dashboard")
    dashboard = section[section.index("```yaml") : section.index("```\n", 10)]
    ids = fresh_entity_ids("en")

    active = [
        line for line in dashboard.splitlines() if not line.strip().startswith("#")
    ]
    used = set(ENTITY_ID.findall("\n".join(active)))
    commented = set(ENTITY_ID.findall(dashboard)) - used

    assert used
    assert used <= set(ids)
    # Only entities that are enabled on a new installation; the others are
    # commented out with a hint to enable them first
    assert all(ids[i].entity_registry_enabled_default for i in used)
    assert commented <= set(ids)
    assert not any(ids[i].entity_registry_enabled_default for i in commented)


def test_dashboard_table_has_the_german_ids() -> None:
    section = readme_section("Ready-Made Dashboard")
    rows = re.findall(r"^\| `([\w.]+)` \| `([\w.]+)` \|$", section, re.MULTILINE)
    english, german = fresh_entity_ids("en"), fresh_entity_ids("de")

    assert rows
    for en_id, de_id in rows:
        assert en_id in english
        assert de_id in german
        assert english[en_id] is german[de_id]
    # Every ID of the dashboard is in the table
    assert {en_id for en_id, _ in rows} == set(
        ENTITY_ID.findall(section[: section.index("```\n", 10)])
    )


def test_cold_weather_automation_uses_real_ids() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    start = readme.index("### Cold Weather\n")
    section = readme[start : readme.index("### Backup Outlet\n", start)]
    used = set(ENTITY_ID.findall(section))
    ids = fresh_entity_ids("en")

    assert used == {
        "sensor.solakon_one_battery_min_temperature",
        "switch.solakon_one_home_assistant_control",
    }
    assert all(ids[i].entity_registry_enabled_default for i in used)


def test_force_charge_request_is_opt_in() -> None:
    """Only read once enabled: the register is untested on most firmware."""
    d = description("binary_sensor", "bms1_force_charge")

    assert not d.entity_registry_enabled_default
    assert d.entity_category is EntityCategory.DIAGNOSTIC
    assert d.value_fn is not None
    assert d.value_fn(1) is True
    assert d.value_fn(0) is False
