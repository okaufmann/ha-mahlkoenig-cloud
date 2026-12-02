"""Constants for the Mahlkönig Cloud integration."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Final

DOMAIN: Final = "mahlkoenig_cloud"
LOGGER = logging.getLogger(__package__)

BASE_URL: Final = "https://sync.mahlkoenig.com/api"

CONF_UPDATE_INTERVAL: Final = "update_interval"
DEFAULT_UPDATE_INTERVAL: Final = 0  # Minutes; 0 means only on request.
MAX_UPDATE_INTERVAL: Final = 1440

# Grinds are read for the last 24 hours on every update. The endpoint has no
# paging, so the range stays short.
WINDOW: Final = timedelta(hours=24)

# Fired once for every grind that is newer than the last one seen.
EVENT_GRIND: Final = f"{DOMAIN}_grind"
