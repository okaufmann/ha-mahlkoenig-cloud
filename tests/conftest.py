"""Fixtures for the Mahlkönig Cloud tests."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.mahlkoenig_cloud.const import BASE_URL, DOMAIN

LOGIN_URL = f"{BASE_URL}/security-service/auth/token"
FIND_URL = f"{BASE_URL}/mobile-service/grind-event/find"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components."""


@pytest.fixture(autouse=True)
def no_retry_delay() -> Generator[None]:
    """Retry transient failures at once."""
    with patch("custom_components.mahlkoenig_cloud.api.RETRY_DELAY", 0):
        yield


def event(uuid: str | None, device_date: str | None, weight: int = 18000, duration: int = 4200) -> dict[str, Any]:
    """A grind event shaped like the cloud sends it."""
    return {
        "eventUuid": uuid,
        "deviceId": "E64WS-0001",
        "deviceDate": device_date,
        "payload": {
            "weightActual": weight,
            "weightRecipe": 18000,
            "dddActual": 250,
            "durationActual": duration,
            "recipeMode": "GBW",
            "successful": True,
        },
    }


class FakeCloud:
    """Answers login and grind-event/find. Queued answers are used first, then the defaults."""

    def __init__(self, mocker: AiohttpClientMocker) -> None:
        self.login_queue: list[tuple[int, Any]] = []
        self.find_queue: list[tuple[int, Any]] = []
        self.login_default: tuple[int, Any] = (200, {"accessToken": "token-123"})
        self.events: list[dict[str, Any]] = []
        self.logins = 0
        self.finds: list[dict[str, Any]] = []
        mocker.post(LOGIN_URL, side_effect=self._login)
        mocker.post(FIND_URL, side_effect=self._find)
        self._mocker = mocker

    async def _login(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        self.logins += 1
        status, body = self.login_queue.pop(0) if self.login_queue else self.login_default
        return AiohttpClientMockResponse(method, url, status=status, json=body)

    async def _find(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        self.finds.append(data)
        headers = self._mocker.mock_calls[-1][3] or {}
        if self.find_queue:
            status, body = self.find_queue.pop(0)
        elif headers.get("Authorization") != "Bearer token-123":
            status, body = 401, None
        else:
            status, body = 200, self.events
        return AiohttpClientMockResponse(method, url, status=status, json=body)


@pytest.fixture
def cloud(aioclient_mock: AiohttpClientMocker) -> FakeCloud:
    """A fake Mahlkönig cloud."""
    return FakeCloud(aioclient_mock)


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A config entry for a home account."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="kaffee@example.com",
        unique_id="kaffee@example.com",
        data={"username": "kaffee@example.com", "password": "secret"},
    )
