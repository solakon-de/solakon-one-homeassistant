"""Repairs notice: discharge above 800 W only reaches the backup outlet."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DEFAULT_NAME, DOMAIN
from .remote_control import register_value_to_simple_mode

# From this battery control unit (BMS) firmware on, the device keeps the grid
# plug at 800 W by itself (tested 2026-12), so discharge above 800 W only
# reaches the backup outlet. Version register: high byte major, low byte minor.
BMS_VERSION_KEY = "bms1_version"
MIN_BMS_VERSION = 0x0206  # 2.006
GRID_PLUG_LIMIT = 800  # W
# Registers the notice reads on every poll
NOTICE_KEYS = (BMS_VERSION_KEY, "remote_control", "remote_active_power")
ISSUE_TRANSLATION_KEY = "backup_outlet_discharge"
LEARN_MORE_URL = (
    "https://github.com/solakon-de/solakon-one-homeassistant#discharge-power"
)


def limits_grid_plug(data: Mapping[str, Any]) -> bool:
    """Return if the device keeps the grid plug at 800 W by itself."""
    version = data.get(BMS_VERSION_KEY)
    return isinstance(version, int) and version >= MIN_BMS_VERSION


def discharge_power(data: Mapping[str, Any]) -> float:
    """Return the power the device is told to discharge, 0 when it isn't."""
    mode, power = data.get("remote_control"), data.get("remote_active_power")
    if not isinstance(mode, int) or not isinstance(power, (int, float)):
        return 0
    simple_mode = register_value_to_simple_mode(mode)
    if simple_mode == "1":  # positive discharges
        return power
    if simple_mode == "3":  # negative discharges
        return -power
    return 0


@callback
def async_check_discharge(
    hass: HomeAssistant, entry_id: str, data: Mapping[str, Any] | None
) -> None:
    """Raise the notice once the device discharges with more than 800 W.

    Not persistent: after a restart it shows again only when more than 800 W
    is set again. Once ignored in Repairs it stays hidden.
    """
    if (
        not data
        or discharge_power(data) <= GRID_PLUG_LIMIT
        or not limits_grid_plug(data)
    ):
        return
    issue_id = f"{ISSUE_TRANSLATION_KEY}_{entry_id}"
    if (issue := ir.async_get(hass).async_get_issue(DOMAIN, issue_id)) and (
        issue.active
    ):
        # Already shown: don't rewrite it on every poll
        return
    # The integration creates one device per config entry
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)
    device = devices[0] if devices else None
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        learn_more_url=LEARN_MORE_URL,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_TRANSLATION_KEY,
        translation_placeholders={
            "name": (device.name_by_user or device.name or DEFAULT_NAME)
            if device
            else DEFAULT_NAME,
            "power": f"{discharge_power(data):g}",
        },
    )


@callback
def async_watch_discharge(
    hass: HomeAssistant, entry_id: str, coordinator: DataUpdateCoordinator
) -> Callable[[], None]:
    """Check every poll, whoever set the power; returns the function to stop."""
    return coordinator.async_add_listener(
        lambda: async_check_discharge(hass, entry_id, coordinator.data)
    )
