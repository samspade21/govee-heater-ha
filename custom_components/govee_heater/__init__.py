"""The Govee Space Heater integration."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import GoveeClient
from .const import DOMAIN
from .coordinator import GoveeHeaterConfigEntry, GoveeHeaterCoordinator

PLATFORMS: list[Platform] = [Platform.CLIMATE, Platform.SWITCH]


async def async_setup_entry(hass: HomeAssistant, entry: GoveeHeaterConfigEntry) -> bool:
    """Set up the heaters of one Govee API key."""
    client = GoveeClient(async_get_clientsession(hass), entry.data[CONF_API_KEY])
    coordinator = GoveeHeaterCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    @callback
    def remove_stale_devices() -> None:
        """Drop the devices of heaters no longer on the account."""
        if not coordinator.data.heaters:
            # An empty list is far more likely a hiccup than every heater
            # being removed, and removing a device discards customizations.
            return
        registry = dr.async_get(hass)
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
            ours = {ident for domain, ident in device.identifiers if domain == DOMAIN}
            if ours and not ours & set(coordinator.data.heaters):
                registry.async_remove_device(device.id)

    remove_stale_devices()
    entry.async_on_unload(coordinator.async_add_listener(remove_stale_devices))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: GoveeHeaterConfigEntry
) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: GoveeHeaterConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow removing a device only once its heater is gone from the account."""
    if entry.state is not ConfigEntryState.LOADED:
        # Nothing to check against; a heater still on the account comes back.
        return True
    heaters = entry.runtime_data.data.heaters
    return not any(
        domain == DOMAIN and ident in heaters for domain, ident in device.identifiers
    )
