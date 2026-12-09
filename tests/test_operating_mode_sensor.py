import json
from pathlib import Path

import pytest

from custom_components.solakon_one.sensor import (
    OPERATING_MODES,
    SENSOR_ENTITY_DESCRIPTIONS,
)


def test_operating_mode_sensor_maps_register_values_to_options() -> None:
    description = next(
        d for d in SENSOR_ENTITY_DESCRIPTIONS if d.key == "operating_mode"
    )

    assert description.options == OPERATING_MODES
    assert description.value_fn is not None
    assert description.value_fn(1) == "1"
    # Home Assistant raises for enum values outside the options
    assert description.value_fn(5) is None
    assert description.value_fn(3) is None


def test_operating_mode_sensor_only_offers_what_the_device_reads_back() -> None:
    """49203 reads back 0 self-consumption, 1 feed-in, 2 backup, 7 surplus."""
    assert OPERATING_MODES == ["0", "1", "2", "7"]


@pytest.mark.parametrize("language", ["en", "de"])
def test_operating_mode_labels_cover_the_options(language: str) -> None:
    path = (
        Path(__file__).parents[1]
        / "custom_components/solakon_one/translations"
        / f"{language}.json"
    )
    entity = json.loads(path.read_text(encoding="utf-8"))["entity"]

    assert sorted(entity["sensor"]["operating_mode"]["state"]) == OPERATING_MODES
    assert "home_assistant_control" in entity["switch"]
    assert "control_power" in entity["number"]
    assert sorted(entity["select"]["remote_control_mode"]["state"]) == ["0", "1", "3"]
    for retired in ("force_duration", "force_power", "remote_reactive_power"):
        assert retired not in entity["number"]
    assert "force_mode" not in entity["select"]
