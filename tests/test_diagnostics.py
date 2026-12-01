"""Tests for diagnostics."""

import json

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.govee_heater.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import API_KEY, OFFICE


async def test_diagnostics_are_redacted(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    data = await async_get_config_entry_diagnostics(hass, setup_entry)
    text = json.dumps(data)
    for secret in (API_KEY, OFFICE, "Office Heater"):
        assert secret not in text
    heater = data["heaters"][0]
    assert heater["sku"] == "H7130"
    assert heater["state"]["power"] is True
    assert "powerSwitch" in heater["instances"]
