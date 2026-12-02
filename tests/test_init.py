"""End-to-end tests: setup, sensors, grind events and failures, against a fake cloud."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events, async_fire_time_changed

from custom_components.mahlkoenig_cloud.const import CONF_UPDATE_INTERVAL, DOMAIN, EVENT_GRIND

from .conftest import FakeCloud, event

NOW = "2026-11-18 09:00:00+00:00"  # 10:00 in Zurich
LAST = "sensor.mahlkonig_last_grind"


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config.async_set_time_zone("Europe/Zurich")
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def refresh(hass: HomeAssistant, cloud: FakeCloud, freezer: FrozenDateTimeFactory) -> None:
    """What the automation does: ask for an update of one of the sensors.

    Home Assistant debounces requested refreshes for 10 seconds, so time moves on first.
    """
    await async_setup_component(hass, "homeassistant", {})
    freezer.tick(timedelta(seconds=11))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    finds = len(cloud.finds)
    await hass.services.async_call("homeassistant", "update_entity", {"entity_id": LAST}, blocking=True)
    await hass.async_block_till_done()
    assert len(cloud.finds) > finds, "the update request did not reach the cloud"


@pytest.mark.freeze_time(NOW)
async def test_sensors_show_the_newest_grind(
    hass: HomeAssistant, cloud: FakeCloud, config_entry: MockConfigEntry
) -> None:
    cloud.events = [
        event("yesterday", "2026-11-17T20:00:00.000Z"),
        event("b", "2026-11-18T08:30:00.000Z", weight=18240, duration=4310),
        event("a", "2026-11-18T07:15:00.000Z"),
    ]
    grinds = async_capture_events(hass, EVENT_GRIND)
    await setup(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    state = hass.states.get(LAST)
    assert state.state == "2026-11-18T08:30:00+00:00"
    assert state.attributes["event_uuid"] == "b"
    assert hass.states.get("sensor.mahlkonig_last_dose").state == "18.24"
    assert hass.states.get("sensor.mahlkonig_last_grind_duration").state == "4.31"
    assert hass.states.get("sensor.mahlkonig_grinds_today").state == "2"
    # The first update only records a baseline.
    assert grinds == []


@pytest.mark.freeze_time(NOW)
async def test_each_new_grind_fires_one_event(
    hass: HomeAssistant, cloud: FakeCloud, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    cloud.events = [event("a", "2026-11-18T07:15:00.000Z")]
    grinds = async_capture_events(hass, EVENT_GRIND)
    await setup(hass, config_entry)

    cloud.events += [event("c", "2026-11-18T08:50:00.000Z"), event("b", "2026-11-18T08:40:00.000Z")]
    await refresh(hass, cloud, freezer)
    assert [e.data["event_uuid"] for e in grinds] == ["b", "c"]
    assert grinds[1].data["entry_id"] == config_entry.entry_id
    assert grinds[1].data["dose_g"] == 18.0
    assert grinds[1].data["ground_at"] == "2026-11-18T08:50:00+00:00"
    assert hass.states.get(LAST).state == "2026-11-18T08:50:00+00:00"

    await refresh(hass, cloud, freezer)
    assert len(grinds) == 2


@pytest.mark.freeze_time(NOW)
async def test_stored_grind_survives_restart_and_quiet_days(
    hass: HomeAssistant,
    cloud: FakeCloud,
    config_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
) -> None:
    hass_storage[f"{DOMAIN}.{config_entry.entry_id}"] = {
        "version": 1,
        "key": f"{DOMAIN}.{config_entry.entry_id}",
        "data": {"last_grind": {"event_uuid": "old", "ground_at": "2026-11-10T07:00:00+00:00", "dose_g": 17.5}},
    }
    grinds = async_capture_events(hass, EVENT_GRIND)
    await setup(hass, config_entry)
    # Nothing in the last 24 hours: the stored grind stays.
    assert hass.states.get(LAST).state == "2026-11-10T07:00:00+00:00"
    assert hass.states.get("sensor.mahlkonig_last_dose").state == "17.5"
    assert hass.states.get("sensor.mahlkonig_grinds_today").state == "0"
    assert grinds == []

    # A grind made while Home Assistant was down is announced on the next update.
    cloud.events = [event("new", "2026-11-18T08:00:00.000Z")]
    await refresh(hass, cloud, freezer)
    assert [e.data["event_uuid"] for e in grinds] == ["new"]


@pytest.mark.freeze_time(NOW)
async def test_cloud_failure_and_recovery_announce_nothing_twice(
    hass: HomeAssistant, cloud: FakeCloud, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    cloud.events = [event("a", "2026-11-18T07:15:00.000Z")]
    grinds = async_capture_events(hass, EVENT_GRIND)
    await setup(hass, config_entry)

    cloud.find_queue = [(503, None), (503, None)]
    await refresh(hass, cloud, freezer)
    assert hass.states.get(LAST).state == STATE_UNAVAILABLE

    # A grind during the outage is announced once, when the cloud is back.
    cloud.events.append(event("b", "2026-11-18T08:45:00.000Z"))
    await refresh(hass, cloud, freezer)
    assert hass.states.get(LAST).state == "2026-11-18T08:45:00+00:00"
    assert [e.data["event_uuid"] for e in grinds] == ["b"]


async def test_rejected_password_starts_reauth(
    hass: HomeAssistant, cloud: FakeCloud, config_entry: MockConfigEntry
) -> None:
    cloud.login_default = (401, None)
    await setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]
    assert cloud.logins == 1


async def test_cloud_down_at_start_retries_later(
    hass: HomeAssistant, cloud: FakeCloud, config_entry: MockConfigEntry
) -> None:
    cloud.login_default = (503, None)
    await setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.freeze_time(NOW)
async def test_only_on_request_by_default(
    hass: HomeAssistant, cloud: FakeCloud, config_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await setup(hass, config_entry)
    assert len(cloud.finds) == 1
    freezer.tick(timedelta(hours=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(cloud.finds) == 1


@pytest.mark.freeze_time(NOW)
async def test_interval_from_options(hass: HomeAssistant, cloud: FakeCloud, freezer: FrozenDateTimeFactory) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="kaffee@example.com",
        data={"username": "kaffee@example.com", "password": "secret"},
        options={CONF_UPDATE_INTERVAL: 10},
    )
    await setup(hass, entry)
    freezer.tick(timedelta(minutes=10, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(cloud.finds) == 2


async def test_unload_and_remove(
    hass: HomeAssistant, cloud: FakeCloud, config_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    await setup(hass, config_entry)
    assert f"{DOMAIN}.{config_entry.entry_id}" in hass_storage
    assert await hass.config_entries.async_remove(config_entry.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{config_entry.entry_id}" not in hass_storage
