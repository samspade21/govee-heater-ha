"""Async client for the Govee Open API (cloud).

Govee space heaters have no local API, so everything goes through
``openapi.api.govee.com`` with the user's personal API key.
"""

import asyncio
import logging
from typing import Any, Final
import uuid

import aiohttp

from .const import API_BASE

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT: Final = aiohttp.ClientTimeout(total=20)


class GoveeError(Exception):
    """Base error for the Govee client."""


class GoveeConnectionError(GoveeError):
    """The API could not be reached."""


class GoveeAuthError(GoveeError):
    """The API key was rejected."""


class GoveeApiError(GoveeError):
    """The API answered with an error or an unexpected body."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Initialize the error."""
        super().__init__(message)
        self.status = status


class GoveeRateLimitError(GoveeApiError):
    """The API asked us to slow down."""

    def __init__(self, retry_after: float | None) -> None:
        """Initialize the error."""
        super().__init__("Rate limited by the Govee API", 429)
        self.retry_after = retry_after


def _retry_after(headers: Any) -> float | None:
    """Read a Retry-After header given in seconds."""
    try:
        return float(headers.get("Retry-After"))
    except TypeError, ValueError:
        return None


class GoveeClient:
    """Minimal async client for one Govee API key."""

    def __init__(self, session: aiohttp.ClientSession, api_key: str) -> None:
        """Initialize the client."""
        self._session = session
        self._api_key = api_key

    async def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send a request and return the decoded body."""
        body = None
        if payload is not None:
            body = {"requestId": str(uuid.uuid4()), "payload": payload}
        try:
            async with self._session.request(
                method,
                f"{API_BASE}{path}",
                json=body,
                headers={"Govee-API-Key": self._api_key},
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                if resp.status in (401, 403):
                    raise GoveeAuthError("The Govee API key was rejected")
                if resp.status == 429:
                    raise GoveeRateLimitError(_retry_after(resp.headers))
                try:
                    data = await resp.json(content_type=None)
                except ValueError as err:
                    raise GoveeApiError(
                        f"Govee returned a body that is not JSON ({resp.status})",
                        resp.status,
                    ) from err
        except (TimeoutError, aiohttp.ClientError) as err:
            raise GoveeConnectionError(f"Could not reach Govee: {err}") from err

        if not isinstance(data, dict):
            raise GoveeApiError(
                f"Unexpected Govee response ({resp.status})", resp.status
            )
        # Errors can also come back as HTTP 200 with an error code in the body.
        code = data.get("code", resp.status)
        if code in (401, 403):
            raise GoveeAuthError("The Govee API key was rejected")
        if code == 429:
            raise GoveeRateLimitError(_retry_after(resp.headers))
        if resp.status != 200 or code != 200:
            message = data.get("message") or data.get("msg") or "no error message"
            raise GoveeApiError(f"Govee error {code}: {str(message)[:200]}", code)
        return data

    async def async_get_devices(self) -> list[dict[str, Any]]:
        """Return every device on the account, with its capabilities."""
        data = await self._request("GET", "/user/devices")
        devices = data.get("data")
        if not isinstance(devices, list):
            raise GoveeApiError("Govee returned no device list")
        return [device for device in devices if isinstance(device, dict)]

    async def async_get_state(self, sku: str, device: str) -> list[dict[str, Any]]:
        """Return the current capability states of one device."""
        data = await self._request(
            "POST", "/device/state", {"sku": sku, "device": device}
        )
        payload = data.get("payload")
        capabilities = (
            payload.get("capabilities") if isinstance(payload, dict) else None
        )
        if not isinstance(capabilities, list):
            raise GoveeApiError("Govee returned no device state")
        return [cap for cap in capabilities if isinstance(cap, dict)]

    async def async_control(
        self, sku: str, device: str, cap_type: str, instance: str, value: Any
    ) -> None:
        """Send one command to a device."""
        _LOGGER.debug("Sending %s=%s to a %s", instance, value, sku)
        data = await self._request(
            "POST",
            "/device/control",
            {
                "sku": sku,
                "device": device,
                "capability": {"type": cap_type, "instance": instance, "value": value},
            },
        )
        # A 200 can still carry a failed command; heat level and Auto Stop
        # never read back, so this is the only chance to notice.
        capability = data.get("capability")
        state = capability.get("state") if isinstance(capability, dict) else None
        status = state.get("status") if isinstance(state, dict) else None
        if status != "success":
            raise GoveeApiError(f"Govee did not apply {instance}: {status!r}")

    async def async_get_states(
        self, devices: list[tuple[str, str]], parallel: int = 3
    ) -> list[list[dict[str, Any]] | GoveeError]:
        """Read several devices, a few at a time; errors are returned in place."""
        limiter = asyncio.Semaphore(parallel)

        async def one(sku: str, device: str) -> list[dict[str, Any]] | GoveeError:
            async with limiter:
                try:
                    return await self.async_get_state(sku, device)
                except GoveeAuthError, GoveeRateLimitError:
                    raise
                except GoveeError as err:
                    return err

        return await asyncio.gather(*(one(sku, device) for sku, device in devices))
