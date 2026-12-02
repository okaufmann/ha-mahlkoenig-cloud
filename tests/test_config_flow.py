"""Tests of the config and options flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mahlkoenig_cloud.api import MahlkoenigAuthError, MahlkoenigConnectionError
from custom_components.mahlkoenig_cloud.const import CONF_UPDATE_INTERVAL, DOMAIN

LOGIN = "custom_components.mahlkoenig_cloud.config_flow.MahlkoenigClient.async_login"
SETUP = "custom_components.mahlkoenig_cloud.async_setup_entry"


async def test_user_flow(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    with patch(LOGIN, AsyncMock()) as login, patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": " Kaffee@Example.com ", "password": "secret"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Kaffee@Example.com"
    assert result["data"] == {"username": "Kaffee@Example.com", "password": "secret"}
    assert result["result"].unique_id == "kaffee@example.com"
    login.assert_awaited_once()


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (MahlkoenigAuthError("no"), "invalid_auth"),
        (MahlkoenigConnectionError("down"), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_user_flow_errors_then_success(hass: HomeAssistant, error: Exception, key: str) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch(LOGIN, AsyncMock(side_effect=error)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "kaffee@example.com", "password": "wrong"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": key}
    with patch(LOGIN, AsyncMock()), patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "kaffee@example.com", "password": "secret"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_same_account_only_once(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch(LOGIN, AsyncMock()) as login:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "KAFFEE@example.com", "password": "secret"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    login.assert_not_awaited()


async def test_reauth(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    with patch(LOGIN, AsyncMock(side_effect=MahlkoenigAuthError("no"))):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"password": "still wrong"})
    assert result["errors"] == {"base": "invalid_auth"}
    with patch(LOGIN, AsyncMock()), patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"password": "new"})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data["password"] == "new"


async def test_options(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    with patch(SETUP, return_value=True):
        result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_UPDATE_INTERVAL: 5.0})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {CONF_UPDATE_INTERVAL: 5}
