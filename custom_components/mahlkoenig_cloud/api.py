"""Client for the Mahlkönig Sync cloud.

It uses the endpoints of the Sync mobile app. Unlike the store API they work
for a home account without a store ID and without the Sync scale.
"""

from __future__ import annotations

import asyncio
import math
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, tzinfo
from typing import Any

import aiohttp

from .const import BASE_URL, LOGGER

TOKEN_MAX_AGE = 5 * 60  # Seconds. The token lasts about 8 minutes.
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=20)
RETRY_DELAY = 2.0  # Seconds before the one retry of a transient failure.

# The token key is not documented; these are the names seen across app versions.
TOKEN_KEYS = ("access_token", "accessToken", "token", "id_token", "jwt")


class MahlkoenigError(Exception):
    """Base error of the Mahlkönig cloud."""


class MahlkoenigAuthError(MahlkoenigError):
    """The cloud rejected the credentials."""


class MahlkoenigConnectionError(MahlkoenigError):
    """The cloud could not be reached or failed."""


class _TransientError(Exception):
    """A failure worth one retry: no connection, a timeout or a 5xx."""


@dataclass(frozen=True, slots=True)
class Grind:
    """One grind as the cloud reports it, in grams, seconds and UTC."""

    event_uuid: str
    ground_at: datetime
    device_id: str | None = None
    dose_g: float | None = None
    target_dose_g: float | None = None
    grind_size_um: int | None = None
    duration_s: float | None = None
    recipe_mode: str | None = None
    successful: bool | None = None

    @classmethod
    def from_event(cls, event: Any, grinder_tz: tzinfo) -> Grind | None:
        """Build a grind from a grind-event/find entry, or None if it is unusable."""
        if not isinstance(event, dict):
            return None
        uuid = event.get("eventUuid")
        ground_at = _ground_at(event, grinder_tz)
        if not isinstance(uuid, str) or not uuid or ground_at is None:
            return None
        payload = event.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        size = _number(payload.get("dddActual"))
        return cls(
            event_uuid=uuid,
            ground_at=ground_at,
            device_id=str(event["deviceId"]) if event.get("deviceId") is not None else None,
            dose_g=_thousandths(payload.get("weightActual")),
            target_dose_g=_thousandths(payload.get("weightRecipe")),
            grind_size_um=round(size) if size is not None else None,
            duration_s=_thousandths(payload.get("durationActual")),
            recipe_mode=str(payload["recipeMode"]) if payload.get("recipeMode") is not None else None,
            successful=payload["successful"] if isinstance(payload.get("successful"), bool) else None,
        )

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-safe dict, for storage and events."""
        data = asdict(self)
        data["ground_at"] = self.ground_at.isoformat()
        return data

    @classmethod
    def from_dict(cls, data: Any) -> Grind | None:
        """Rebuild a grind stored with as_dict."""
        if not isinstance(data, dict):
            return None
        try:
            ground_at = datetime.fromisoformat(data["ground_at"])
            return cls(**{**data, "ground_at": ground_at.astimezone(UTC)})
        except (KeyError, TypeError, ValueError):
            return None


class MahlkoenigClient:
    """Reads grinds from the Mahlkönig Sync cloud."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str,
        grinder_tz: tzinfo = UTC,
        base_url: str = BASE_URL,
    ) -> None:
        """Initialise the client. grinder_tz is used for events without deviceDate."""
        self._session = session
        self._username = username
        self._password = password
        self._grinder_tz = grinder_tz
        self._base_url = base_url.rstrip("/")
        self._token: str | None = None
        self._token_time = 0.0

    async def async_login(self) -> None:
        """Log in. A rejected login raises MahlkoenigAuthError and is never retried."""
        try:
            status, data = await self._post(
                "/security-service/auth/token",
                {"username": self._username, "password": self._password},
            )
        except _TransientError as err:
            raise MahlkoenigConnectionError(str(err)) from err
        if status in (400, 401, 403):
            raise MahlkoenigAuthError(f"Login rejected (HTTP {status})")
        if status >= 300:
            raise MahlkoenigConnectionError(f"Login failed (HTTP {status})")
        token = None
        if isinstance(data, dict):
            token = next((str(data[key]) for key in TOKEN_KEYS if data.get(key)), None)
        if token is None:
            raise MahlkoenigError("Login response contained no token")
        self._token = token
        self._token_time = time.monotonic()

    async def async_get_grinds(self, start: datetime, end: datetime) -> list[Grind]:
        """Return the grinds whose device date lies in [start, end]."""
        events = await self.async_get_raw_events(start, end)
        grinds = [grind for event in events if (grind := Grind.from_event(event, self._grinder_tz)) is not None]
        LOGGER.debug("grind-event/find returned %d events, %d usable", len(events), len(grinds))
        return grinds

    def parse_event(self, event: Any) -> Grind | None:
        """Parse one raw event with this client's grinder timezone."""
        return Grind.from_event(event, self._grinder_tz)

    async def async_get_raw_events(self, start: datetime, end: datetime) -> list[Any]:
        """Return the raw grind events whose device date lies in [start, end]."""
        if self._token is None or time.monotonic() - self._token_time > TOKEN_MAX_AGE:
            await self.async_login()
        body = {
            "deviceDateRange": {"from": _iso_utc(start), "to": _iso_utc(end)},
            "orderBy": "deviceDate",
            "orderDir": "ASC",
            "loadDevice": False,
            "deviceIds": None,
            "storeIds2": None,
            "storeIds": None,
            "regionIds": None,
            "companyIds": None,
        }
        status, data = await self._find(body)
        if status in (401, 403):
            # The kept token expired early: log in once more.
            await self.async_login()
            status, data = await self._find(body)
            if status in (401, 403):
                raise MahlkoenigAuthError(f"grind-event/find rejected the new token (HTTP {status})")
        if status >= 300:
            raise MahlkoenigConnectionError(f"grind-event/find failed (HTTP {status})")
        if not isinstance(data, list):
            raise MahlkoenigError("grind-event/find did not return a list")
        return data

    async def _find(self, body: dict[str, Any]) -> tuple[int, Any]:
        try:
            return await self._post("/mobile-service/grind-event/find", body, self._token)
        except _TransientError as err:
            raise MahlkoenigConnectionError(str(err)) from err

    async def _post(self, path: str, body: dict[str, Any], token: str | None = None) -> tuple[int, Any]:
        """POST with one retry of transient failures. Returns status and JSON body."""
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        for attempt in (1, 2):
            try:
                async with self._session.post(
                    self._base_url + path, json=body, headers=headers, timeout=REQUEST_TIMEOUT
                ) as resp:
                    if resp.status >= 500:
                        raise _TransientError(f"HTTP {resp.status} from {path}")
                    if resp.status >= 300:
                        return resp.status, None
                    try:
                        return resp.status, await resp.json(content_type=None)
                    except ValueError as err:
                        raise MahlkoenigError(f"Invalid JSON from {path}") from err
            except (TimeoutError, aiohttp.ClientError, _TransientError) as err:
                if attempt == 2:
                    raise _TransientError(str(err) or type(err).__name__) from err
                LOGGER.debug("Retrying %s after %s", path, err)
                await asyncio.sleep(RETRY_DELAY)
        raise AssertionError("unreachable")


def _iso_utc(value: datetime) -> str:
    value = value.astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def _parse(value: Any, tz: tzinfo) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(UTC)


def _ground_at(event: dict[str, Any], grinder_tz: tzinfo) -> datetime | None:
    """deviceDate is UTC; localDate has no offset and is read in the grinder's timezone."""
    return _parse(event.get("deviceDate"), UTC) or _parse(event.get("localDate"), grinder_tz)


def _number(value: Any) -> float | None:
    """A number, also from a numeric string, like PHP's is_numeric in the CMS."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _thousandths(value: Any) -> float | None:
    """Weights and durations arrive in milligrams and milliseconds."""
    number = _number(value)
    return round(number / 1000, 2) if number is not None else None
