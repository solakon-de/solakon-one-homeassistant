"""Modbus communication for Solakon ONE."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping
from typing import Any, cast

from bitflags import BitFlags
from pymodbus.client import AsyncModbusTcpClient

from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .const import (
    CONF_DEVICE_ID,
    DEFAULT_DEVICE_ID,
    DEFAULT_MANUFACTURER,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    REGISTERS,
)
from .exceptions import CannotConnect, ReadFailed
from .models import is_one_pro, max_charge_power, one_pro_design_energy

_LOGGER = logging.getLogger(__name__)

# Maximum number of registers that can be read in a single Modbus request
_MAX_BATCH_SIZE = 125
# Maximum gap between registers before starting a new batch
_BATCH_GAP_THRESHOLD = 10
# Address spans (start, end exclusive) that the device reads in one request
# including the undocumented registers in between. Verified on a Solakon ONE;
# in the 49xxx range the device truncates such responses.
_CONTIGUOUS_SPANS: tuple[tuple[int, int], ...] = ((39053, 39153), (39201, 39287))
# Registers marked "interval": "slow" are read at most once per this many seconds
SLOW_INTERVAL = 60.0
# Slow values are dropped when their last successful read is older than this
SLOW_MAX_AGE = 3 * SLOW_INTERVAL


# Writable register types: number of registers and the raw value range
_WRITE_TYPES: dict[str, tuple[int, int, int]] = {
    "u16": (1, 0, 0xFFFF),
    "i16": (1, -0x8000, 0x7FFF),
    "u32": (2, 0, 0xFFFFFFFF),
    "i32": (2, -0x80000000, 0x7FFFFFFF),
}
_TYPE_ALIASES = {"uint16": "u16", "int16": "i16", "uint32": "u32", "int32": "i32"}


def encode_register_value(key: str, value: float) -> list[int]:
    """Return the register words for a value, the reverse of the register read.

    The value is multiplied by the register scale and rounded. A value that does
    not fit the register type is rejected instead of being clamped.
    """
    config = REGISTERS[key]
    data_type = str(config.get("type", "u16"))
    data_type = _TYPE_ALIASES.get(data_type, data_type)
    if data_type not in _WRITE_TYPES:
        raise ValueError(f"Register {key} of type {data_type} can't be written")
    count, low, high = _WRITE_TYPES[data_type]
    raw = round(value * float(cast(float, config.get("scale", 1))))
    if not low <= raw <= high:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="value_out_of_range",
            translation_placeholders={"key": key, "value": f"{value:g}"},
        )
    if count == 1:
        return [raw & 0xFFFF]
    raw &= 0xFFFFFFFF
    return [(raw >> 16) & 0xFFFF, raw & 0xFFFF]


def _same_span(start: int, end: int) -> bool:
    """Check if the address range lies inside one verified contiguous span."""
    return any(lo <= start and end <= hi for lo, hi in _CONTIGUOUS_SPANS)


def compute_register_batches(
    registers: dict[str, dict[str, Any]],
    static: bool = False,
    slow: bool | None = None,
    keys: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Compute optimized batches of contiguous register reads.

    Groups registers that are close together (within _BATCH_GAP_THRESHOLD)
    into single Modbus read operations to minimize round-trips.

    Args:
        registers: The REGISTERS dict from const.py.
        static: If True, only include registers with "static": True.
                If False, only include registers without "static": True.
        slow: If True, only include registers with "interval": "slow"; if False,
              only those without. None includes both.
        keys: If given, only include these register keys.

    Returns a list of batch descriptors:
        [
            {
                "address": start_address,
                "count": total_registers_to_read,
                "keys": [(key, offset, count, config), ...]
            },
            ...
        ]
    """
    # Filter and collect entries with their address info
    entries: list[tuple[str, dict[str, Any]]] = []
    for key, config in registers.items():
        is_static = config.get("static", False)
        is_slow = config.get("interval") == "slow"
        if is_static != static:
            continue
        if slow is not None and is_slow != slow:
            continue
        if keys is not None and key not in keys:
            continue
        entries.append((key, config))

    if not entries:
        return []

    # Sort by address, then by key name for deterministic ordering
    entries.sort(key=lambda e: (e[1]["address"], e[0]))

    batches: list[dict[str, Any]] = []
    batch_start = entries[0][1]["address"]
    batch_end = batch_start + entries[0][1].get("count", 1)
    batch_keys: list[tuple[str, int, int, dict[str, Any]]] = [
        (entries[0][0], 0, entries[0][1].get("count", 1), entries[0][1])
    ]

    for key, config in entries[1:]:
        addr = config["address"]
        count = config.get("count", 1)
        entry_end = addr + count

        # Check if this entry fits in the current batch
        gap = addr - batch_end
        new_total = entry_end - batch_start

        fits = gap <= _BATCH_GAP_THRESHOLD or _same_span(batch_start, entry_end)
        if fits and new_total <= _MAX_BATCH_SIZE:
            # Extend the batch
            offset = addr - batch_start
            batch_keys.append((key, offset, count, config))
            if entry_end > batch_end:
                batch_end = entry_end
        else:
            # Finalize current batch and start a new one
            batches.append(
                {
                    "address": batch_start,
                    "count": batch_end - batch_start,
                    "keys": list(batch_keys),
                }
            )
            batch_start = addr
            batch_end = entry_end
            batch_keys = [(key, 0, count, config)]

    # Finalize last batch
    batches.append(
        {
            "address": batch_start,
            "count": batch_end - batch_start,
            "keys": list(batch_keys),
        }
    )

    return batches


class Bitfield16(BitFlags):
    nbits = 16


class Bitfield32(BitFlags):
    nbits = 32


class SolakonModbusHub:
    """Modbus hub for Solakon ONE device."""

    def __init__(
        self,
        hass: HomeAssistant,
        host: str,
        port: int,
        device_id: int,
        scan_interval: int,
    ) -> None:
        """Initialize the Modbus hub."""
        self._hass = hass
        self._host = host
        self._port = port
        self._device_id = device_id
        self.scan_interval = scan_interval
        self._lock = asyncio.Lock()
        self._client = AsyncModbusTcpClient(
            host=self._host,
            port=self._port,
            timeout=5,
        )
        # Pre-compute batched register groups for efficient reading
        self._static_batches = compute_register_batches(REGISTERS, static=True)
        self._static_data: dict[str, Any] = {}
        self._slow_data: dict[str, Any] = {}
        self._slow_read_at: float | None = None
        self.set_polled_keys(None)

    def set_polled_keys(self, keys: set[str] | None) -> None:
        """Limit the dynamic reads to these register keys (None reads all)."""
        self._dynamic_batches = compute_register_batches(
            REGISTERS, static=False, slow=False, keys=keys
        )
        self._slow_batches = compute_register_batches(
            REGISTERS, static=False, slow=True, keys=keys
        )
        self._slow_data = {}
        self._slow_read_at = None
        _LOGGER.debug(
            "Computed %d dynamic, %d slow and %d static batches",
            len(self._dynamic_batches),
            len(self._slow_batches),
            len(self._static_batches),
        )

    @property
    def device_info(self) -> dict[str, Any]:
        """Return model and serial number from the static registers."""
        return {
            "model": self._static_data.get("model_name"),
            "serial_number": self._static_data.get("serial_number"),
        }

    @property
    def max_charge_power(self) -> int:
        """Return the rated charge power of the connected model in W."""
        return max_charge_power(self.device_info)

    @property
    def connected(self) -> bool:
        """Check if client is connected."""
        return self._client is not None and self._client.connected

    async def async_setup(self) -> None:
        """Set up the Modbus connection."""
        try:
            _LOGGER.info(
                f"Attempting to connect to Modbus TCP at {self._host}:{self._port}"
            )

            # Connect to the device
            await self._client.connect()

            if self._client.connected:
                _LOGGER.info(f"Successfully connected to {self._host}:{self._port}")

                # Test the connection with a simple read
                try:
                    test_result = await self._client.read_holding_registers(
                        address=30000,
                        count=1,
                        device_id=self._device_id,
                    )

                    if test_result.isError():
                        _LOGGER.warning(f"Test read returned error: {test_result}")
                    else:
                        _LOGGER.info(
                            f"Test read successful, device_id={self._device_id}"
                        )
                except Exception as e:
                    _LOGGER.warning(f"Test read exception: {e}")

                # Read static registers once after successful connection
                await self._async_read_static_registers()
            else:
                _LOGGER.error(f"Failed to connect to {self._host}:{self._port}")
                raise CannotConnect(f"Failed to connect to {self._host}:{self._port}")

        except Exception as err:
            _LOGGER.error(f"Connection setup error: {err}")
            raise

    async def async_close(self) -> None:
        """Close the Modbus connection."""
        if self._client:
            try:
                self._client.close()
            except Exception:
                pass

    async def async_test_connection(self) -> bool:
        """Test the Modbus connection."""
        try:
            if not self.connected:
                _LOGGER.error("Client not connected for test")
                return False

            _LOGGER.debug(
                f"Testing connection to {self._host}:{self._port} with device_id={self._device_id}"
            )

            result = await self._client.read_holding_registers(
                address=30000,  # Model name register
                count=1,
                device_id=self._device_id,  # Using device_id
            )

            if not result.isError():
                _LOGGER.info("Connection test successful")
                return True

            _LOGGER.error(f"Connection test failed: {result}")
            return False

        except Exception as err:
            _LOGGER.error(f"Connection test error: {err}")
            return False

    async def async_get_device_info(self) -> dict[str, Any]:
        """Get device information."""
        try:
            if not self.connected:
                await self.async_setup()

            if not self.connected:
                return {
                    "manufacturer": DEFAULT_MANUFACTURER,
                    "name": DEFAULT_NAME,
                }

            model_name = None
            serial_number = None

            try:
                model_result = await self._client.read_holding_registers(
                    address=30000, count=16, device_id=self._device_id
                )

                serial_result = await self._client.read_holding_registers(
                    address=30016, count=16, device_id=self._device_id
                )

                if not model_result.isError():
                    model_name = convert_string(model_result.registers)
                if not serial_result.isError():
                    serial_number = convert_string(serial_result.registers)

            except Exception as e:
                _LOGGER.debug(f"Device info read error: {e}")

            return {
                "manufacturer": DEFAULT_MANUFACTURER,
                "model": model_name,
                "name": model_name or DEFAULT_NAME,
                "serial_number": serial_number,
            }

        except Exception as err:
            _LOGGER.error(f"Failed to get device info: {err}")
            return {
                "manufacturer": DEFAULT_MANUFACTURER,
                "name": DEFAULT_NAME,
            }

    async def _async_read_batches(
        self, batches: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], int]:
        """Read register batches, return the processed values and the batches read."""
        data: dict[str, Any] = {}
        read = 0

        for batch in batches:
            batch_start = time.monotonic()
            batch_addr = batch["address"]
            batch_count = batch["count"]
            batch_keys = batch["keys"]
            key_names = [k[0] for k in batch_keys]

            try:
                result = await self._client.read_holding_registers(
                    address=batch_addr,
                    count=batch_count,
                    device_id=self._device_id,
                )

                if result.isError():
                    _LOGGER.debug(
                        "Error reading batch at address %d (count=%d, keys=%s): %s",
                        batch_addr,
                        batch_count,
                        key_names,
                        result,
                    )
                    continue

                read += 1
                # Extract each key's registers from the batch result
                for key, offset, count, config in batch_keys:
                    key_regs = result.registers[offset : offset + count]
                    value = self._process_register_value(key_regs, config)
                    if value is not None:
                        data[key] = value

            except Exception as err:
                _LOGGER.debug(
                    "Failed to read batch at address %d (count=%d, keys=%s): %s",
                    batch_addr,
                    batch_count,
                    key_names,
                    err,
                )
            finally:
                batch_elapsed = time.monotonic() - batch_start
                _LOGGER.debug(
                    "Batch at address %d (%d regs, %d keys) took %.3fs",
                    batch_addr,
                    batch_count,
                    len(batch_keys),
                    batch_elapsed,
                )

        return data, read

    async def _async_read_static_registers(self) -> None:
        """Read static registers (device info) once per connection."""
        if not self._static_batches:
            return

        _LOGGER.debug("Reading %d static register batches", len(self._static_batches))
        start = time.monotonic()

        async with self._lock:
            static_data, _ = await self._async_read_batches(self._static_batches)
        # A failed batch must not drop what an earlier read found
        self._static_data = self._static_data | static_data

        elapsed = time.monotonic() - start
        _LOGGER.debug(
            "Static registers read complete: %d values in %.3fs",
            len(self._static_data),
            elapsed,
        )

    async def async_read_registers(self) -> dict[str, Any]:
        """Read all configured registers using batched reads."""
        data: dict[str, Any] = {}

        if not self.connected:
            try:
                await self.async_setup()
            except Exception:
                return data

        if not self.connected:
            _LOGGER.error("Client not connected for register read")
            return data

        # The model decides on limits and capacity, so it is read until it succeeds
        if "serial_number" not in self._static_data:
            await self._async_read_static_registers()

        async with self._lock:
            lock_start = time.monotonic()
            data, fast_read = await self._async_read_batches(self._dynamic_batches)
            batch_count = len(self._dynamic_batches)
            if self._slow_batches and (
                self._slow_read_at is None
                or lock_start - self._slow_read_at >= SLOW_INTERVAL
            ):
                slow_data, _ = await self._async_read_batches(self._slow_batches)
                if slow_data:
                    self._slow_data = slow_data
                    self._slow_read_at = lock_start
                batch_count += len(self._slow_batches)
            lock_elapsed = time.monotonic() - lock_start
            _LOGGER.debug(
                "Lock held for %.3fs total. Register read: %d batches and %d values",
                lock_elapsed,
                batch_count,
                len(data),
            )

        if self._dynamic_batches and not fast_read:
            raise ReadFailed("No register could be read from the device")

        # Merge in slow data (read once per SLOW_INTERVAL) and static data.
        # Values whose read keeps failing are dropped instead of shown as current.
        if (
            self._slow_read_at is not None
            and time.monotonic() - self._slow_read_at >= SLOW_MAX_AGE
        ):
            self._slow_data = {}
        data.update(self._slow_data)
        if self._static_data:
            data.update(self._static_data)

        design_energy = data.get("bms1_design_energy")
        if design_energy is not None and is_one_pro(self.device_info):
            data["bms1_design_energy"] = one_pro_design_energy(design_energy)

        return data

    def _process_register_value(
        self, registers: list[int], config: dict[str, Any]
    ) -> Any:
        """Process register values based on their configuration."""
        if not registers:
            return None

        data_type = str(config.get("type", "uint16"))
        scale = float(config.get("scale", 1))
        value: Any = None

        try:
            if data_type in ("uint16", "u16"):
                value = registers[0]
            elif data_type in ("int16", "i16"):
                value = registers[0]
                if value > 0x7FFF:
                    value = value - 0x10000
            elif data_type in ("uint32", "u32"):
                if len(registers) < 2:
                    return None
                value = (registers[0] << 16) | registers[1]
            elif data_type in ("int32", "i32"):
                if len(registers) < 2:
                    return None
                value = (registers[0] << 16) | registers[1]
                if value > 0x7FFFFFFF:
                    value = value - 0x100000000
            elif data_type == "bitfield16":
                value = convert_bitfield16(registers, config.get("bit", 0))
            elif data_type == "bitfield32":
                value = convert_bitfield32(registers, config.get("bit", 0))
            elif data_type == "string":
                return convert_string(registers)
            else:
                value = registers[0]

            # Apply scaling if defined
            if scale != 1 and value is not None:
                value = float(value) / scale
            return value

        except Exception as err:
            _LOGGER.debug(f"Failed to process register value: {err}")
            return None

    async def async_write_register(self, address: int, value: int) -> bool:
        """Write a single register."""
        if not self.connected:
            return False

        async with self._lock:
            try:
                # Using device_id parameter
                result = await self._client.write_register(
                    address=address, value=value, device_id=self._device_id
                )

                if result.isError():
                    _LOGGER.error(f"Failed to write register at {address}: {result}")
                    return False
                return True

            except Exception as err:
                _LOGGER.error(f"Failed to write register at {address}: {err}")
                return False

    async def async_write_registers(self, address: int, values: list[int]) -> bool:
        """Write multiple registers."""
        if not self.connected:
            return False

        async with self._lock:
            try:
                # Using device_id parameter
                result = await self._client.write_registers(
                    address=address, values=values, device_id=self._device_id
                )

                if result.isError():
                    _LOGGER.error(f"Failed to write registers at {address}: {result}")
                    return False
                return True

            except Exception as err:
                _LOGGER.error(f"Failed to write registers at {address}: {err}")
                return False

    async def async_write_value(self, key: str, value: float) -> None:
        """Write a value to the register of key, raise if it was not written."""
        words = encode_register_value(key, value)
        address = cast(int, REGISTERS[key]["address"])
        if not self.connected:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="not_connected",
                translation_placeholders={"key": key},
            )
        _LOGGER.debug(f"Writing {key}={value} to {address}: {words}")
        if len(words) == 1:
            written = await self.async_write_register(address, words[0])
        else:
            written = await self.async_write_registers(address, words)
        if not written:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"key": key, "address": str(address)},
            )


def get_modbus_hub(hass: HomeAssistant, data: Mapping[str, Any]) -> SolakonModbusHub:
    """Creates the hub to interact with the modbus."""
    return SolakonModbusHub(
        hass,
        data[CONF_HOST],
        data[CONF_PORT],
        data.get(CONF_DEVICE_ID, DEFAULT_DEVICE_ID),
        data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
    )


def convert_bitfield16(registers: list[int], bit: int) -> bool | None:
    """Convert bitfield16 registers to boolean."""
    if bit > 15:
        return None
    bitfield = Bitfield16(registers[0])
    return bool(bitfield[f"bit_{bit}"])


def convert_bitfield32(registers: list[int], bit: int) -> bool | None:
    """Convert bitfield32 registers to boolean."""
    if len(registers) < 2 or bit > 31:
        return None
    bitfield = Bitfield32((registers[0] << 16) | registers[1])
    return bool(bitfield[f"bit_{bit}"])


def convert_string(registers: list[int]) -> str | None:
    """Convert registers to string."""
    chars = []
    for val in registers:
        chars.append(chr((val >> 8) & 0xFF))
        chars.append(chr(val & 0xFF))
    text = "".join(chars).rstrip("\x00").strip()
    return text if text else None
