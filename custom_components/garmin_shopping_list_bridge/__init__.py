"""A narrowly scoped Garmin API hosted by Home Assistant itself."""

from __future__ import annotations

from awesomeversion import AwesomeVersion

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, MIN_HA_VERSION
from .api import CompleteView, ItemsView
from .runtime import BridgeRuntime, EntryRuntime, make_store, validate_storage

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the two views exactly once, including across entry reloads."""
    if AwesomeVersion(HA_VERSION) < AwesomeVersion(MIN_HA_VERSION):
        return False
    if DOMAIN not in hass.data:
        hass.data[DOMAIN] = BridgeRuntime()
        hass.http.register_view(ItemsView(hass))
        hass.http.register_view(CompleteView(hass))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load persisted authentication before exposing an entry."""
    entity_id = entry.data.get("entity_id")
    binding_id = entry.data.get("binding_id")
    if not isinstance(entity_id, str) or not entity_id.startswith("todo."):
        raise ConfigEntryError("Invalid to-do entity binding")
    if not isinstance(binding_id, str) or len(binding_id) != 32:
        raise ConfigEntryError("Invalid binding ID")
    store = make_store(hass, entry.entry_id)
    try:
        data = await store.async_load()
        if data is None:
            data = {
                "entity_id": entity_id,
                "binding_id": binding_id,
                "credential": None,
                "receipts": {},
            }
            await store.async_save(data)
    except Exception:
        raise ConfigEntryNotReady("Bridge storage is unavailable") from None
    if not validate_storage(data, entity_id, binding_id):
        raise ConfigEntryError("Invalid bridge storage; access has been disabled")
    hass.data[DOMAIN].entries[entry.entry_id] = EntryRuntime(
        entry.entry_id, entity_id, binding_id, store, data
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Invalidate immediately, then remove under the serialized operation lock."""
    entries = hass.data[DOMAIN].entries
    runtime = entries.get(entry.entry_id)
    if runtime is not None:
        runtime.active = False
        async with runtime.lock:
            # Requests already waiting on the lock recheck registry and auth.
            if entries.get(entry.entry_id) is runtime:
                entries.pop(entry.entry_id)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete private storage only when the configuration is deleted."""
    await make_store(hass, entry.entry_id).async_remove()
