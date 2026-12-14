"""Tests for the discharge power limit."""

from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.solakon_one.const import REGISTERS
from custom_components.solakon_one.power_limit import (
    MAX_CHARGE_POWER,
    MAX_DISCHARGE_POWER,
    async_cap_remote_power,
    i32_to_words,
    power_range,
    setpoint_range,
    validate_power,
)

ACTIVE = REGISTERS["remote_active_power"]["address"]


def test_limits() -> None:
    # The setpoint is the total output incl. the backup outlet (#321, #324)
    assert MAX_DISCHARGE_POWER == 1200
    assert MAX_CHARGE_POWER == 1200


@pytest.mark.parametrize(
    ("value", "limits"),
    [
        # Bit 1 = 0: positive discharges
        (1, (-1200, 1200)),
        (5, (-1200, 1200)),
        (9, (-1200, 1200)),
        (13, (-1200, 1200)),
        # Bit 1 = 1: positive charges
        (3, (-1200, 1200)),
        (7, (-1200, 1200)),
        (11, (-1200, 1200)),
        (15, (-1200, 1200)),
        # Off, also with direction bits set
        (0, None),
        (2, None),
        # Unknown: both sides limited
        (None, (-1200, 1200)),
        ("x", (-1200, 1200)),
    ],
)
def test_setpoint_range_follows_the_direction(
    value: object, limits: tuple[int, int] | None
) -> None:
    assert setpoint_range(value) == limits


@pytest.mark.parametrize("value", [0, 1, 3, None])
def test_grid_export_limit_never_above_1200(value: object) -> None:
    assert power_range("grid_export_power_limit", value) == (0, 1200)


def test_unrelated_register_is_not_limited() -> None:
    assert power_range("minimum_soc", 1) is None


def test_validate_power_rejects_more_than_1200() -> None:
    with pytest.raises(ServiceValidationError) as err:
        validate_power("remote_active_power", 1201, 1)
    assert err.value.translation_key == "discharge_power_limit_exceeded"
    with pytest.raises(ServiceValidationError):
        validate_power("remote_active_power", -1201, 3)
    for mode in (1, 3):
        validate_power("remote_active_power", 1200, mode)
        validate_power("remote_active_power", -1200, mode)


@pytest.mark.parametrize(
    ("value", "words"),
    [(800, [0, 800]), (0x12345, [0x1, 0x2345]), (-800, [0xFFFF, 0xFCE0])],
)
def test_i32_to_words(value: int, words: list[int]) -> None:
    assert i32_to_words(value) == words


@pytest.mark.parametrize(
    ("remote_control", "setpoint", "capped"),
    [(1, 5000, 1200), (3, -5000, -1200)],
)
async def test_cap_lowers_the_setpoint_into_the_range(
    remote_control: int, setpoint: int, capped: int
) -> None:
    hub = AsyncMock()
    hub.async_write_registers.return_value = True

    await async_cap_remote_power(hub, {"remote_active_power": setpoint}, remote_control)

    hub.async_write_registers.assert_awaited_once_with(ACTIVE, i32_to_words(capped))


@pytest.mark.parametrize(
    ("remote_control", "setpoint"),
    [(1, 1200), (1, -1200), (3, 1200), (3, -1200), (0, 5000)],
)
async def test_cap_leaves_a_setpoint_within_range(
    remote_control: int, setpoint: int
) -> None:
    hub = AsyncMock()

    await async_cap_remote_power(hub, {"remote_active_power": setpoint}, remote_control)

    hub.async_write_registers.assert_not_awaited()


@pytest.mark.parametrize("data", [None, {}, {"remote_active_power": None}])
async def test_cap_fails_when_setpoint_is_unknown(data: dict | None) -> None:
    hub = AsyncMock()

    with pytest.raises(HomeAssistantError) as err:
        await async_cap_remote_power(hub, data, 1)

    assert err.value.translation_key == "discharge_setpoint_unknown"


async def test_cap_fails_when_write_fails() -> None:
    hub = AsyncMock()
    hub.async_write_registers.return_value = False

    with pytest.raises(HomeAssistantError) as err:
        await async_cap_remote_power(hub, {"remote_active_power": 5000}, 1)

    assert err.value.translation_key == "discharge_setpoint_write_failed"
