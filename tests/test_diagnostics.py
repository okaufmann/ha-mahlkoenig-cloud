"""Tests of the diagnostics."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from .conftest import FakeCloud, event

NOW = "2026-11-18 09:00:00+00:00"


@pytest.mark.freeze_time(NOW)
async def test_diagnostics_show_the_raw_cloud_answer_without_credentials(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, cloud: FakeCloud, config_entry: MockConfigEntry
) -> None:
    cloud.events = [event("a", "2026-11-12T07:15:00.000Z"), event(None, "2026-11-18T08:00:00.000Z")]
    await async_setup_component(hass, "diagnostics", {})
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    diag = await get_diagnostics_for_config_entry(hass, hass_client, config_entry)

    check = diag["cloud_check_7_days"]
    assert check["raw_events"] == 2
    assert check["usable_events"] == 1
    assert check["newest_usable"] == "2026-11-12T07:15:00+00:00"
    assert check["unusable_samples"][0]["eventUuid"] is None
    assert cloud.finds[-1]["deviceDateRange"]["from"] == "2026-11-11T09:00:00.000Z"
    assert diag["entry"]["data"] == {"username": "**REDACTED**", "password": "**REDACTED**"}
    assert diag["entry"]["title"] == "**REDACTED**"
    assert "secret" not in str(diag)
    assert "kaffee@example.com" not in str(diag)


async def test_diagnostics_report_cloud_errors(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, cloud: FakeCloud, config_entry: MockConfigEntry
) -> None:
    await async_setup_component(hass, "diagnostics", {})
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    cloud.find_queue = [(503, None), (503, None)]
    diag = await get_diagnostics_for_config_entry(hass, hass_client, config_entry)

    assert diag["cloud_check_7_days"]["error"].startswith("MahlkoenigConnectionError")
