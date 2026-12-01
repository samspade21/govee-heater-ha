"""Tests for the API client."""

from aiohttp import ClientError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.govee_heater.api import (
    GoveeApiError,
    GoveeAuthError,
    GoveeClient,
    GoveeConnectionError,
    GoveeRateLimitError,
)
from custom_components.govee_heater.const import API_BASE

from .conftest import API_KEY, OFFICE, SKU, FakeGovee

DEVICES = f"{API_BASE}/user/devices"


def client(hass: HomeAssistant) -> GoveeClient:
    return GoveeClient(async_get_clientsession(hass), API_KEY)


async def test_get_devices(hass: HomeAssistant, govee: FakeGovee) -> None:
    devices = await client(hass).async_get_devices()
    assert [d["device"] for d in devices][:2] == [OFFICE, govee.devices[1]["device"]]


async def test_get_state_and_control(hass: HomeAssistant, govee: FakeGovee) -> None:
    api = client(hass)
    caps = await api.async_get_state(SKU, OFFICE)
    assert {c["instance"] for c in caps} >= {"powerSwitch", "workMode"}
    await api.async_control(
        SKU, OFFICE, "devices.capabilities.on_off", "powerSwitch", 0
    )
    assert govee.controls == [(OFFICE, "powerSwitch", 0)]


async def test_bad_key(hass: HomeAssistant, govee: FakeGovee) -> None:
    govee.api_key = "other"
    with pytest.raises(GoveeAuthError):
        await client(hass).async_get_devices()


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"status": 403, "text": ""}, GoveeAuthError),
        ({"status": 500, "text": "oops"}, GoveeApiError),
        ({"status": 200, "json": ["not", "a", "dict"]}, GoveeApiError),
        ({"status": 200, "json": {"code": 401, "message": "no"}}, GoveeAuthError),
        (
            {"status": 200, "json": {"code": 429, "message": "slow"}},
            GoveeRateLimitError,
        ),
        ({"status": 200, "json": {"code": 400, "msg": "bad"}}, GoveeApiError),
        ({"status": 200, "json": {"code": 200, "data": "x"}}, GoveeApiError),
        ({"exc": ClientError("boom")}, GoveeConnectionError),
        ({"exc": TimeoutError()}, GoveeConnectionError),
    ],
)
async def test_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    kwargs: dict,
    error: type[Exception],
) -> None:
    aioclient_mock.get(DEVICES, **kwargs)
    with pytest.raises(error):
        await client(hass).async_get_devices()


async def test_rate_limit_retry_after(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(DEVICES, status=429, headers={"Retry-After": "30"}, text="")
    with pytest.raises(GoveeRateLimitError) as err:
        await client(hass).async_get_devices()
    assert err.value.retry_after == 30


async def test_rate_limit_without_header(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(DEVICES, status=429, text="")
    with pytest.raises(GoveeRateLimitError) as err:
        await client(hass).async_get_devices()
    assert err.value.retry_after is None


async def test_state_without_payload(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{API_BASE}/device/state", json={"code": 200, "payload": None})
    with pytest.raises(GoveeApiError):
        await client(hass).async_get_state(SKU, OFFICE)


async def test_get_states_returns_errors_in_place(
    hass: HomeAssistant, govee: FakeGovee
) -> None:
    govee.fail(OFFICE, 500)
    office, den = await client(hass).async_get_states(
        [(SKU, OFFICE), (SKU, govee.devices[1]["device"])]
    )
    assert isinstance(office, GoveeApiError)
    assert isinstance(den, list)


async def test_get_states_raises_auth(hass: HomeAssistant, govee: FakeGovee) -> None:
    govee.api_key = "other"
    with pytest.raises(GoveeAuthError):
        await client(hass).async_get_states([(SKU, OFFICE)])
