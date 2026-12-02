"""The Mahlkönig Cloud integration: grinds of a Mahlkönig grinder from the Sync cloud."""

from __future__ import annotations

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import MahlkoenigClient
from .coordinator import STORAGE_VERSION, MahlkoenigConfigEntry, MahlkoenigCoordinator, storage_key

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: MahlkoenigConfigEntry) -> bool:
    """Set up Mahlkönig Cloud from a config entry."""
    client = MahlkoenigClient(
        async_get_clientsession(hass),
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        grinder_tz=dt_util.get_default_time_zone(),
    )
    coordinator = MahlkoenigCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MahlkoenigConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: MahlkoenigConfigEntry) -> None:
    """Forget the stored last grind when the entry is deleted."""
    await Store(hass, STORAGE_VERSION, storage_key(entry)).async_remove()
