"""The Solakon ONE integration."""

from __future__ import annotations

import logging

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .backup_outlet_notice import async_watch_discharge
from .const import DOMAIN, PLATFORMS
from .control import HomeAssistantControl
from .coordinator import SolakonDataCoordinator
from .modbus import get_modbus_hub
from .polling import polled_keys
from .types import SolakonConfigEntry, SolakonData

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: SolakonConfigEntry) -> bool:
    """Set up Solakon ONE from a config entry."""
    hub = get_modbus_hub(hass, entry.data | entry.options)  # let options override data
    hub.set_polled_keys(polled_keys(hass, entry))

    try:
        await hub.async_setup()

        if not await hub.async_test_connection():
            raise ConfigEntryNotReady("Cannot connect to Solakon ONE device")
    except Exception as err:
        # The client reconnects on its own, so it has to be closed before a retry
        await hub.async_close()
        if isinstance(err, ConfigEntryNotReady):
            raise
        raise ConfigEntryNotReady(err) from err

    coordinator = SolakonDataCoordinator(hass, hub)
    # Coordinator isn't tied to a config entry object, so call a regular refresh
    # rather than async_config_entry_first_refresh which is only supported
    # for coordinators that are created with a config entry.
    await coordinator.async_refresh()

    control = HomeAssistantControl(hass, hub, coordinator)
    entry.runtime_data = SolakonData(hub=hub, coordinator=coordinator, control=control)
    entry.async_on_unload(control.async_start())
    entry.async_on_unload(async_watch_discharge(hass, entry.entry_id, coordinator))

    async def async_release_on_stop(_: Event) -> None:
        await control.async_release()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, async_release_on_stop)
    )
    async_remove_retired_entities(hass, entry)
    async_remove_leftover_devices(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    return True


# Entities that are no longer provided. Their registry entries are removed, so
# they don't stay behind as "no longer provided" on the device page.
RETIRED_ENTITIES = (
    ("number", "remote_reactive_power"),
    ("number", "force_duration"),
    ("number", "force_power"),
    ("select", "force_mode"),
    # Replaced by the backup_outlet switch: EPS and UPS work the same
    ("select", "eps_output"),
)


def async_remove_retired_entities(
    hass: HomeAssistant, entry: SolakonConfigEntry
) -> None:
    """Remove the registry entries of entities this version no longer provides."""
    registry = er.async_get(hass)
    for platform, key in RETIRED_ENTITIES:
        entity_id = registry.async_get_entity_id(
            platform, DOMAIN, f"{entry.entry_id}_{key}"
        )
        if entity_id is not None:
            _LOGGER.info(f"Removing {entity_id}, it is no longer provided")
            registry.async_remove(entity_id)


def async_remove_leftover_devices(
    hass: HomeAssistant, entry: SolakonConfigEntry
) -> None:
    """Remove the devices of this entry other than the Solakon ONE itself.

    A development version split the entities over sub-devices (battery,
    inverter, ...). Their entities, including disabled ones, move back to the
    main device first: removing a device also removes the registry entries of
    its entities, with their settings.
    """
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    main_identifiers = {(DOMAIN, entry.entry_id)}
    devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    main = next((d for d in devices if d.identifiers == main_identifiers), None)
    if main is None:
        return
    for device in devices:
        if device is main:
            continue
        for entity in er.async_entries_for_device(
            entity_registry, device.id, include_disabled_entities=True
        ):
            entity_registry.async_update_entity(entity.entity_id, device_id=main.id)
        _LOGGER.info(f"Removing device {device.name}, it is no longer provided")
        device_registry.async_remove_device(device.id)


async def async_unload_entry(hass: HomeAssistant, entry: SolakonConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.control.async_release()
        await entry.runtime_data.hub.async_close()

    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: SolakonConfigEntry) -> None:
    """Reload the config entry after its options changed."""
    await hass.config_entries.async_reload(entry.entry_id)
