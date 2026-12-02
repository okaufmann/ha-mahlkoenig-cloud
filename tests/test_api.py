"""Tests of the cloud client."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.mahlkoenig_cloud.api import (
    Grind,
    MahlkoenigAuthError,
    MahlkoenigClient,
    MahlkoenigConnectionError,
)

from .conftest import FakeCloud, event

ZURICH = ZoneInfo("Europe/Zurich")
START = datetime(2026, 11, 18, 0, 0, tzinfo=UTC)
END = datetime(2026, 11, 18, 23, 59, 59, 999000, tzinfo=UTC)


def client(hass: HomeAssistant) -> MahlkoenigClient:
    return MahlkoenigClient(async_get_clientsession(hass), "kaffee@example.com", "secret", grinder_tz=ZURICH)


def test_grams_seconds_and_utc() -> None:
    grind = Grind.from_event(event("a", "2026-11-18T07:15:00.000Z", weight=18240, duration=4310), ZURICH)
    assert grind is not None
    assert grind.ground_at == datetime(2026, 11, 18, 7, 15, tzinfo=UTC)
    assert grind.dose_g == 18.24
    assert grind.duration_s == 4.31
    assert grind.target_dose_g == 18.0
    assert grind.grind_size_um == 250
    assert grind.recipe_mode == "GBW"
    assert grind.successful is True


def test_local_date_is_read_in_the_grinder_timezone() -> None:
    raw = event("a", None)
    raw["localDate"] = "2026-11-18T08:15:00"
    grind = Grind.from_event(raw, ZURICH)
    assert grind is not None
    assert grind.ground_at == datetime(2026, 11, 18, 7, 15, tzinfo=UTC)


@pytest.mark.parametrize(
    "raw",
    [
        event(None, "2026-11-18T07:15:00.000Z"),
        event("", "2026-11-18T07:15:00.000Z"),
        event("a", None),
        event("a", "not a date"),
        "not an object",
    ],
)
def test_unusable_events_are_skipped(raw: object) -> None:
    assert Grind.from_event(raw, ZURICH) is None


def test_numbers_may_arrive_as_strings() -> None:
    raw = event("a", "2026-11-18T07:15:00Z")
    raw["payload"].update(weightActual="18240", dddActual="nan", durationActual=None)
    grind = Grind.from_event(raw, ZURICH)
    assert grind is not None
    assert (grind.dose_g, grind.grind_size_um, grind.duration_s) == (18.24, None, None)


def test_stored_grind_round_trips() -> None:
    grind = Grind.from_event(event("a", "2026-11-18T07:15:00Z"), ZURICH)
    assert grind is not None
    assert Grind.from_dict(grind.as_dict()) == grind
    assert Grind.from_dict({"ground_at": "broken"}) is None
    assert Grind.from_dict(None) is None


async def test_reads_grinds_with_the_body_of_the_cms(hass: HomeAssistant, cloud: FakeCloud) -> None:
    cloud.events = [event("a", "2026-11-18T07:15:00.000Z"), event(None, "2026-11-18T08:00:00.000Z")]
    grinds = await client(hass).async_get_grinds(START, END)
    assert [g.event_uuid for g in grinds] == ["a"]
    assert cloud.finds[0] == {
        "deviceDateRange": {"from": "2026-11-18T00:00:00.000Z", "to": "2026-11-18T23:59:59.999Z"},
        "orderBy": "deviceDate",
        "orderDir": "ASC",
        "loadDevice": False,
        "deviceIds": None,
        "storeIds2": None,
        "storeIds": None,
        "regionIds": None,
        "companyIds": None,
    }


@pytest.mark.parametrize("key", ["access_token", "accessToken", "token", "id_token", "jwt"])
async def test_token_keys_of_all_app_versions(hass: HomeAssistant, cloud: FakeCloud, key: str) -> None:
    cloud.login_default = (200, {key: "token-123"})
    assert await client(hass).async_get_grinds(START, END) == []


async def test_token_is_kept_between_reads(hass: HomeAssistant, cloud: FakeCloud) -> None:
    api = client(hass)
    await api.async_get_grinds(START, END)
    await api.async_get_grinds(START, END)
    assert cloud.logins == 1


async def test_old_token_is_renewed_before_reading(hass: HomeAssistant, cloud: FakeCloud) -> None:
    api = client(hass)
    with patch("custom_components.mahlkoenig_cloud.api.time.monotonic", return_value=1000.0):
        await api.async_get_grinds(START, END)
    with patch("custom_components.mahlkoenig_cloud.api.time.monotonic", return_value=1000.0 + 6 * 60):
        await api.async_get_grinds(START, END)
    assert cloud.logins == 2


async def test_rejected_token_logs_in_once_more(hass: HomeAssistant, cloud: FakeCloud) -> None:
    cloud.find_queue = [(401, None)]
    assert await client(hass).async_get_grinds(START, END) == []
    assert cloud.logins == 2
    assert len(cloud.finds) == 2


@pytest.mark.parametrize("status", [400, 401, 403])
async def test_rejected_login_is_not_retried(hass: HomeAssistant, cloud: FakeCloud, status: int) -> None:
    cloud.login_default = (status, {"error": "bad credentials"})
    with pytest.raises(MahlkoenigAuthError):
        await client(hass).async_get_grinds(START, END)
    assert cloud.logins == 1
    assert cloud.finds == []


async def test_server_error_is_retried_once(hass: HomeAssistant, cloud: FakeCloud) -> None:
    cloud.find_queue = [(502, None)]
    assert await client(hass).async_get_grinds(START, END) == []
    assert len(cloud.finds) == 2


async def test_lasting_server_error(hass: HomeAssistant, cloud: FakeCloud) -> None:
    cloud.find_queue = [(503, None), (503, None)]
    with pytest.raises(MahlkoenigConnectionError):
        await client(hass).async_get_grinds(START, END)
    assert len(cloud.finds) == 2


async def test_login_without_token(hass: HomeAssistant, cloud: FakeCloud) -> None:
    cloud.login_default = (200, {"something": "else"})
    with pytest.raises(Exception, match="no token"):
        await client(hass).async_login()
