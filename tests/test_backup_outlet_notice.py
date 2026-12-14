"""Tests for the Repairs notice about discharge above 800 W."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from custom_components.solakon_one import polling
from custom_components.solakon_one.backup_outlet_notice import (
    ISSUE_TRANSLATION_KEY,
    NOTICE_KEYS,
    async_check_discharge,
    async_watch_discharge,
    discharge_power,
    limits_grid_plug,
)

TRANSLATIONS = (
    Path(__file__).parent.parent / "custom_components/solakon_one/translations"
)
MODULE = "custom_components.solakon_one.backup_outlet_notice"
NEW_FIRMWARE = {"bms1_version": 0x0206}
# Remote control on, positive discharges, 1200 W
DISCHARGING = NEW_FIRMWARE | {"remote_control": 1, "remote_active_power": 1200}


@pytest.mark.parametrize(
    ("data", "limited"),
    [
        ({"bms1_version": 0x0206}, True),  # 2.006
        ({"bms1_version": 0x0210}, True),  # 2.016
        ({"bms1_version": 0x0300}, True),  # 3.000
        # Older firmware feeds a setpoint above 800 W into the grid
        ({"bms1_version": 0x0204}, False),  # 2.004
        ({"bms1_version": 0x0203}, False),  # 2.003
        ({"bms1_version": None}, False),
        ({}, False),
    ],
)
def test_grid_plug_limit_from_bms_firmware_2006_on(
    data: dict[str, Any], limited: bool
) -> None:
    assert limits_grid_plug(data) is limited


@pytest.mark.parametrize(
    ("remote_control", "power", "discharge"),
    [
        (1, 1200, 1200),  # bit 1 = 0: positive discharges
        (3, -1200, 1200),  # bit 1 = 1: negative discharges
        (3, 1200, -1200),
        (5, 1200, 1200),  # target bits are ignored
        (0, 1200, 0),  # off
        (None, 1200, 0),  # unknown
        (1, None, 0),
    ],
)
def test_discharge_power_follows_the_direction(
    remote_control: object, power: object, discharge: float
) -> None:
    data = {"remote_control": remote_control, "remote_active_power": power}
    assert discharge_power(data) == discharge


class Issues:
    """Stand-in for the issue and device registries."""

    def __init__(self, existing: Any = None) -> None:
        self.existing = existing

    def check(
        self, data: dict[str, Any] | None, name_by_user: str | None = None
    ) -> MagicMock:
        registry = MagicMock()
        registry.async_get_issue.return_value = self.existing
        device = MagicMock()
        device.name = "Solakon ONE"
        device.name_by_user = name_by_user
        with (
            patch(f"{MODULE}.ir.async_get", return_value=registry),
            patch(f"{MODULE}.dr.async_get"),
            patch(f"{MODULE}.dr.async_entries_for_config_entry", return_value=[device]),
            patch(f"{MODULE}.ir.async_create_issue") as create,
        ):
            async_check_discharge(MagicMock(), "entry", data)
        return create


@pytest.mark.parametrize(
    ("data", "created"),
    [
        (DISCHARGING, True),
        (DISCHARGING | {"remote_active_power": 810}, True),
        (DISCHARGING | {"remote_active_power": 800}, False),
        (DISCHARGING | {"remote_active_power": -1200}, False),  # charging
        (DISCHARGING | {"remote_control": 0}, False),  # off: only stored
        (DISCHARGING | {"bms1_version": 0x0204}, False),
        (None, False),
    ],
)
def test_notice_only_while_discharging_above_800_w_on_new_firmware(
    data: dict[str, Any] | None, created: bool
) -> None:
    create = Issues().check(data)

    assert create.called is created
    if created:
        assert create.call_args.args[2] == f"{ISSUE_TRANSLATION_KEY}_entry"
        kwargs = create.call_args.kwargs
        assert kwargs["translation_key"] == ISSUE_TRANSLATION_KEY
        assert kwargs["is_fixable"] is False
        assert "is_persistent" not in kwargs  # shows again only on the next use


def test_notice_names_the_device_as_shown_in_home_assistant() -> None:
    create = Issues().check(DISCHARGING, name_by_user="Solakon ONE Büro")

    assert create.call_args.kwargs["translation_placeholders"] == {
        "name": "Solakon ONE Büro",
        "power": "1200",
    }


def test_shown_notice_is_not_rewritten_on_every_poll() -> None:
    shown = MagicMock(active=True)

    create = Issues(existing=shown).check(DISCHARGING)

    create.assert_not_called()


def test_notice_from_before_a_restart_shows_again() -> None:
    """Non-persistent issues come back inactive; ignored ones stay hidden in HA."""
    inactive = MagicMock(active=False)

    create = Issues(existing=inactive).check(DISCHARGING)

    create.assert_called_once()


def test_every_poll_is_checked() -> None:
    coordinator = MagicMock()
    coordinator.data = DISCHARGING
    hass = MagicMock()

    stop = async_watch_discharge(hass, "entry", coordinator)
    listener = coordinator.async_add_listener.call_args.args[0]
    with patch(f"{MODULE}.async_check_discharge") as check:
        listener()

    check.assert_called_once_with(hass, "entry", DISCHARGING)
    assert stop is coordinator.async_add_listener.return_value


@pytest.mark.parametrize("language", ["en", "de"])
def test_notice_is_translated(language: str) -> None:
    issue = json.loads((TRANSLATIONS / f"{language}.json").read_text())["issues"][
        ISSUE_TRANSLATION_KEY
    ]

    assert "800 W" in issue["title"]
    assert "{name}" in issue["description"]
    assert "{power}" in issue["description"]


def test_notice_registers_are_always_polled() -> None:
    """The notice needs them even with the BMS version sensor disabled."""
    assert set(NOTICE_KEYS) <= polling.CONTROL_KEYS
