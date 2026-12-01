"""Fixtures: a fake Govee Open API that answers like the real one.

Every ID, name and key here is invented. Shapes mirror real responses,
including the quirks: state always reports Fahrenheit, thermostatToggle reads
as an empty string, and Auto Stop never appears in the state.
"""

from collections.abc import Generator
import copy
from datetime import timedelta
import json
import re
from typing import Any

from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)
from yarl import URL

from custom_components.govee_heater.config_flow import key_id
from custom_components.govee_heater.const import API_BASE, DOMAIN

API_KEY = "00000000-test-key-0000-000000000000"
OFFICE = "AA:BB:CC:DD:EE:FF:00:01"
DEN = "AA:BB:CC:DD:EE:FF:00:02"
SKU = "H7130"

_ON_OFF = {
    "dataType": "ENUM",
    "options": [{"name": "on", "value": 1}, {"name": "off", "value": 0}],
}


def heater_device(device_id: str, name: str, *, oscillation: bool = True) -> dict:
    """Build a heater the way ``/user/devices`` lists it."""
    capabilities = [
        {
            "type": "devices.capabilities.on_off",
            "instance": "powerSwitch",
            "parameters": _ON_OFF,
        },
        {
            "type": "devices.capabilities.toggle",
            "instance": "thermostatToggle",
            "parameters": _ON_OFF,
        },
        {
            "type": "devices.capabilities.temperature_setting",
            "instance": "targetTemperature",
            "parameters": {
                "dataType": "STRUCT",
                "fields": [
                    {
                        "fieldName": "autoStop",
                        "defaultValue": 0,
                        "dataType": "ENUM",
                        "options": [
                            {"name": "Auto Stop", "value": 1},
                            {"name": "Maintain", "value": 0},
                        ],
                        "required": False,
                    },
                    {
                        "fieldName": "temperature",
                        "dataType": "INTEGER",
                        "range": {"min": 5, "max": 30, "precision": 1},
                        "required": True,
                    },
                    {
                        "fieldName": "unit",
                        "defaultValue": "Celsius",
                        "dataType": "ENUM",
                        "options": [
                            {"name": "Celsius", "value": "Celsius"},
                            {"name": "Fahrenheit", "value": "Fahrenheit"},
                        ],
                        "required": False,
                    },
                ],
            },
        },
        {"type": "devices.capabilities.property", "instance": "sensorTemperature"},
        {
            "type": "devices.capabilities.work_mode",
            "instance": "workMode",
            "parameters": {
                "dataType": "STRUCT",
                "fields": [
                    {
                        "fieldName": "workMode",
                        "dataType": "ENUM",
                        "options": [
                            {"name": "Low", "value": 1},
                            {"name": "Medium", "value": 2},
                            {"name": "High", "value": 3},
                        ],
                        "required": True,
                    },
                    {
                        "fieldName": "modeValue",
                        "dataType": "ENUM",
                        "options": [{"defaultValue": 0, "name": "Low"}],
                        "required": False,
                    },
                ],
            },
        },
    ]
    if oscillation:
        capabilities.insert(
            1,
            {
                "type": "devices.capabilities.toggle",
                "instance": "oscillationToggle",
                "parameters": _ON_OFF,
            },
        )
    return {
        "sku": SKU,
        "device": device_id,
        "deviceName": name,
        "type": "devices.types.heater",
        "capabilities": capabilities,
    }


def initial_state() -> dict[str, Any]:
    """Return a heater's state values, keyed by instance."""
    return {
        "online": True,
        "powerSwitch": 1,
        "oscillationToggle": 0,
        "thermostatToggle": "",
        "targetTemperature": {"unit": "Fahrenheit", "targetTemperature": 68},
        "sensorTemperature": 64.0,
        "workMode": {"workMode": 1, "modeValue": 0},
    }


class FakeGovee:
    """State of the fake API; tests change it between refreshes."""

    def __init__(self) -> None:
        """Start with two heaters and a lamp that must be ignored."""
        self.api_key = API_KEY
        self.devices: list[dict[str, Any]] = [
            heater_device(OFFICE, "Office Heater"),
            heater_device(DEN, "Den Heater"),
            {
                "sku": "H6001",
                "device": "AA:BB:CC:DD:EE:FF:00:99",
                "deviceName": "Lamp",
                "type": "devices.types.light",
                "capabilities": [],
            },
        ]
        self.states: dict[str, dict[str, Any]] = {
            OFFICE: initial_state(),
            DEN: initial_state(),
        }
        self.controls: list[tuple[str, str, Any]] = []
        # Path ("devices", "state", "control", or a device id) to an HTTP status.
        self.failures: dict[str, int] = {}
        self.requests: list[str] = []
        self.control_status = "success"

    def fail(self, what: str, status: int) -> None:
        """Make requests for ``what`` fail with ``status`` until cleared."""
        self.failures[what] = status

    def respond(
        self, method: str, url: URL, headers: dict, body: Any
    ) -> tuple[int, Any]:
        """Answer one request."""
        if headers.get("Govee-API-Key") != self.api_key:
            return 401, ""
        path = url.path.removeprefix(URL(API_BASE).path)
        self.requests.append(path)
        payload = (body or {}).get("payload", {})
        device = payload.get("device")
        for what in (path.rsplit("/", 1)[-1], device):
            if what in self.failures:
                return self.failures[what], {
                    "code": self.failures[what],
                    "message": "boom",
                }
        if path == "/user/devices":
            return 200, {"code": 200, "message": "success", "data": self.devices}
        if path == "/device/state":
            values = self.states[device]
            return 200, {
                "requestId": body["requestId"],
                "msg": "success",
                "code": 200,
                "payload": {
                    "sku": payload["sku"],
                    "device": device,
                    "capabilities": [
                        {"type": "x", "instance": key, "state": {"value": value}}
                        for key, value in values.items()
                    ],
                },
            }
        if path == "/device/control":
            cap = payload["capability"]
            self.controls.append((device, cap["instance"], cap["value"]))
            if self.control_status == "success":
                self._apply(device, cap["instance"], cap["value"])
            return 200, {
                "requestId": body["requestId"],
                "msg": "success",
                "code": 200,
                "capability": {**cap, "state": {"status": self.control_status}},
            }
        return 404, {"code": 404, "message": "not found"}

    def _apply(self, device: str, instance: str, value: Any) -> None:
        """Change the state the way the real API reports a command."""
        values = self.states[device]
        if instance in ("powerSwitch", "oscillationToggle"):
            values[instance] = value
        elif instance == "targetTemperature":
            # Read back in Fahrenheit whatever unit was sent; Auto Stop is
            # never reported.
            temp = value["temperature"]
            if value["unit"] == "Celsius":
                temp = round(temp * 9 / 5 + 32, 1)
            values[instance] = {"unit": "Fahrenheit", "targetTemperature": temp}
        # workMode: accepted, but the reported level never changes.


async def advance(hass: HomeAssistant, freezer, interval: timedelta) -> None:
    """Move the clock forward and let everything scheduled until then run."""
    freezer.tick(interval)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components."""


@pytest.fixture
def govee(aioclient_mock: AiohttpClientMocker) -> FakeGovee:
    """Route every API request to a fake Govee API."""
    fake = FakeGovee()

    async def handle(method: str, url: URL, data: Any) -> AiohttpClientMockResponse:
        # The mocker does not pass headers on, but records them first.
        headers = aioclient_mock.mock_calls[-1][3]
        body = json.loads(data) if isinstance(data, str | bytes) else data
        status, payload = fake.respond(
            method, url, dict(headers or {}), copy.deepcopy(body)
        )
        if isinstance(payload, str):
            return AiohttpClientMockResponse(method, url, status=status, text=payload)
        return AiohttpClientMockResponse(method, url, status=status, json=payload)

    pattern = re.compile(rf"^{re.escape(API_BASE)}/")
    aioclient_mock.get(pattern, side_effect=handle)
    aioclient_mock.post(pattern, side_effect=handle)
    return fake


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return a config entry for the fake API key."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Govee Heaters",
        unique_id=key_id(API_KEY),
        data={CONF_API_KEY: API_KEY},
    )


@pytest.fixture
async def setup_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, govee: FakeGovee
) -> MockConfigEntry:
    """Set up the integration against the fake API."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry


@pytest.fixture(autouse=True)
def enable_all_entities(entity_registry_enabled_by_default: None) -> Generator[None]:
    """Enable entities that are disabled by default so tests can read them."""
    return
