"""Coordinator that reads the latest grinds and announces new ones."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from operator import attrgetter
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import Grind, MahlkoenigAuthError, MahlkoenigClient, MahlkoenigError
from .const import CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL, DOMAIN, EVENT_GRIND, LOGGER, WINDOW

STORAGE_VERSION = 1

type MahlkoenigConfigEntry = ConfigEntry[MahlkoenigCoordinator]


def storage_key(entry: ConfigEntry) -> str:
    """Return the key of the store that keeps the last grind of an entry."""
    return f"{DOMAIN}.{entry.entry_id}"


@dataclass(frozen=True, slots=True)
class MahlkoenigData:
    """What the sensors show."""

    last_grind: Grind | None
    grinds_today: int


class MahlkoenigCoordinator(DataUpdateCoordinator[MahlkoenigData]):
    """Reads the grinds of the last 24 hours.

    The last grind is kept in a store, so it survives restarts and quiet days.
    Every grind newer than it fires EVENT_GRIND once. The very first update
    only records a baseline, so installing the integration announces nothing.
    """

    config_entry: MahlkoenigConfigEntry

    def __init__(self, hass: HomeAssistant, entry: MahlkoenigConfigEntry, client: MahlkoenigClient) -> None:
        """Initialise the coordinator. An interval of 0 updates only on request."""
        minutes = entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=minutes) if minutes else None,
        )
        self.client = client
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, storage_key(entry))
        self._last: Grind | None = None
        self._has_baseline = False

    async def _async_setup(self) -> None:
        stored = await self._store.async_load()
        if stored is not None:
            self._last = Grind.from_dict(stored.get("last_grind"))
            self._has_baseline = True

    async def _async_update_data(self) -> MahlkoenigData:
        now = dt_util.utcnow()
        try:
            grinds = await self.client.async_get_grinds(now - WINDOW, now)
        except MahlkoenigAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except MahlkoenigError as err:
            raise UpdateFailed(str(err)) from err

        grinds.sort(key=attrgetter("ground_at"))
        last = self._last
        new = [g for g in grinds if last is None or g.ground_at > last.ground_at] if self._has_baseline else []
        if grinds and (last is None or grinds[-1].ground_at > last.ground_at):
            self._last = grinds[-1]

        if not self._has_baseline or self._last is not last:
            self._has_baseline = True
            await self._store.async_save({"last_grind": self._last.as_dict() if self._last else None})

        for grind in new:
            self.hass.bus.async_fire(EVENT_GRIND, {"entry_id": self.config_entry.entry_id, **grind.as_dict()})

        start_of_day = dt_util.start_of_local_day()
        return MahlkoenigData(
            last_grind=self._last,
            grinds_today=sum(1 for grind in grinds if grind.ground_at >= start_of_day),
        )
