"""Diagnostics: what the cloud returns, to see why grinds do or do not show up."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .api import MahlkoenigError
from .coordinator import MahlkoenigConfigEntry

# Read once more over a longer range than the sensors do, only when diagnostics are downloaded.
CHECK_RANGE = timedelta(days=7)
SAMPLES = 3
TO_REDACT = {CONF_USERNAME, CONF_PASSWORD, "title", "unique_id", "email", "userId", "userName", "token", "accessToken"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: MahlkoenigConfigEntry) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    now = dt_util.utcnow()
    check: dict[str, Any] = {"from": (now - CHECK_RANGE).isoformat(), "to": now.isoformat()}
    try:
        events = await coordinator.client.async_get_raw_events(now - CHECK_RANGE, now)
    except MahlkoenigError as err:
        check["error"] = f"{type(err).__name__}: {err}"
    else:
        parsed = [coordinator.client.parse_event(event) for event in events]
        unusable = [event for event, grind in zip(events, parsed, strict=True) if grind is None]
        usable = [grind for grind in parsed if grind is not None]
        check.update(
            raw_events=len(events),
            usable_events=len(usable),
            newest_usable=max((g.ground_at.isoformat() for g in usable), default=None),
            oldest_raw=events[:SAMPLES],
            newest_raw=events[-SAMPLES:],
            unusable_samples=unusable[:SAMPLES],
        )
    return async_redact_data(
        {
            "entry": entry.as_dict(),
            "last_update_success": coordinator.last_update_success,
            "update_interval": str(coordinator.update_interval),
            "last_grind": data.last_grind.as_dict() if data and data.last_grind else None,
            "grinds_today": data.grinds_today if data else None,
            "cloud_check_7_days": check,
        },
        TO_REDACT,
    )
