"""Base entity for the Govee Space Heater integration."""

from collections.abc import Callable
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import GoveeHeaterConfigEntry, GoveeHeaterCoordinator
from .models import Heater, HeaterState


@callback
def async_add_heater_entities(
    entry: GoveeHeaterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    factory: Callable[[GoveeHeaterCoordinator, str], list[Any]],
) -> None:
    """Create entities for every heater, now and whenever a new one appears."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new_heaters() -> None:
        current = set(coordinator.data.heaters)
        # Forget removed heaters so they are set up again if they come back.
        known.intersection_update(current)
        if new := current - known:
            known.update(new)
            async_add_entities(
                entity
                for device_id in sorted(new)
                for entity in factory(coordinator, device_id)
            )

    add_new_heaters()
    entry.async_on_unload(coordinator.async_add_listener(add_new_heaters))


class GoveeHeaterEntity(CoordinatorEntity[GoveeHeaterCoordinator]):
    """An entity that belongs to one heater."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: GoveeHeaterCoordinator, device_id: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._device_id = device_id
        # Kept so a heater that just left the account still has a description.
        self._last_heater = heater = coordinator.data.heaters[device_id]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            manufacturer=MANUFACTURER,
            model=heater.sku,
            name=heater.name,
        )

    @property
    def heater(self) -> Heater:
        """Return the heater's description."""
        if heater := self.coordinator.data.heaters.get(self._device_id):
            self._last_heater = heater
        return self._last_heater

    @property
    def state_data(self) -> HeaterState | None:
        """Return the heater's latest state, if it could be read."""
        return self.coordinator.data.states.get(self._device_id)

    @property
    def available(self) -> bool:
        """Return whether the heater is reachable."""
        state = self.state_data
        return (
            super().available
            and self._device_id in self.coordinator.data.heaters
            and state is not None
            and state.online is not False
        )
