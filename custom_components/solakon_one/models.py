"""Differences between the Solakon ONE models."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from .const import DEFAULT_MODEL, DEFAULT_NAME

MODEL_ONE_PRO: Final = "ONE Pro"
NAME_ONE_PRO: Final = "Solakon ONE Pro"

ONE_PRO_SERIAL_PREFIX: Final = "3K12"
ONE_PRO_MODEL_NAME: Final = "WF3000"

MAX_CHARGE_POWER: Final = 1200  # W
ONE_PRO_MAX_CHARGE_POWER: Final = 2400  # W

ONE_MODULE_ENERGY: Final = 2110  # Wh
ONE_PRO_MODULE_ENERGY: Final = 2640  # Wh


def is_one_pro(device_info: Mapping[str, Any]) -> bool:
    """Return if the serial number or the model name belongs to a ONE Pro."""
    serial_number = str(device_info.get("serial_number") or "").strip().upper()
    model = str(device_info.get("model") or "").upper().replace("-", "")
    return (
        serial_number.startswith(ONE_PRO_SERIAL_PREFIX) or ONE_PRO_MODEL_NAME in model
    )


def model_name(device_info: Mapping[str, Any]) -> str:
    """Return the product name shown as the device's model."""
    return MODEL_ONE_PRO if is_one_pro(device_info) else DEFAULT_MODEL


def entry_title(device_info: Mapping[str, Any]) -> str:
    """Return the title of a new config entry."""
    return NAME_ONE_PRO if is_one_pro(device_info) else DEFAULT_NAME


def max_charge_power(device_info: Mapping[str, Any]) -> int:
    """Return the rated charge power from the grid in W."""
    return ONE_PRO_MAX_CHARGE_POWER if is_one_pro(device_info) else MAX_CHARGE_POWER


def one_pro_design_energy(value: float) -> float:
    """Return the design energy of a ONE Pro in Wh.

    Its firmware counts every battery module with the 2.11 kWh of the ONE
    (2026-12) instead of 2.64 kWh. Any value that is not a multiple of
    2.11 kWh is kept, so a corrected firmware is not changed again.
    """
    modules, rest = divmod(round(value), ONE_MODULE_ENERGY)
    if modules < 1 or rest:
        return value
    return float(modules * ONE_PRO_MODULE_ENERGY)
