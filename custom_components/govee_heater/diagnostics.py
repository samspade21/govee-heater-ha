"""Diagnostics for the Govee Space Heater integration."""

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant

from .coordinator import GoveeHeaterConfigEntry

# Diagnostics get attached to public issues: device IDs contain the heater's
# MAC address, and names are often rooms or people.
TO_REDACT = {CONF_API_KEY, "device_id", "name"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: GoveeHeaterConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    heaters = list(coordinator.data.heaters.values())
    return async_redact_data(
        {
            "entry": {"data": dict(entry.data), "options": dict(entry.options)},
            "heaters": [
                {
                    **asdict(heater),
                    "instances": sorted(heater.instances),
                    "state": (
                        asdict(state)
                        if (state := coordinator.data.states.get(heater.device_id))
                        else None
                    ),
                    "auto_stop": coordinator.auto_stop.get(heater.device_id),
                }
                for heater in heaters
            ],
        },
        TO_REDACT,
    )
