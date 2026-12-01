"""Auto Stop switch: one per Govee heater.

Auto Stop decides what the heater does on reaching the target: turn itself
off (on) or keep the room at the target (off, "Maintain"). Govee only accepts
it as part of a target-temperature command and never reports it back, so the
last value set here is remembered across restarts and assumed to be current.
"""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import INSTANCE_TARGET_TEMPERATURE, UNIT_TO_HA
from .coordinator import GoveeHeaterConfigEntry, GoveeHeaterCoordinator
from .entity import GoveeHeaterEntity, async_add_heater_entities

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GoveeHeaterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up an Auto Stop switch for each heater that has a thermostat."""
    async_add_heater_entities(
        entry,
        async_add_entities,
        lambda coordinator, device_id: (
            [GoveeAutoStopSwitch(coordinator, device_id)]
            if INSTANCE_TARGET_TEMPERATURE
            in coordinator.data.heaters[device_id].instances
            else []
        ),
    )


class GoveeAutoStopSwitch(GoveeHeaterEntity, SwitchEntity, RestoreEntity):
    """Whether the heater turns off at the target instead of maintaining it."""

    _attr_translation_key = "auto_stop"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_assumed_state = True

    def __init__(self, coordinator: GoveeHeaterCoordinator, device_id: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"{device_id}_auto_stop"

    async def async_added_to_hass(self) -> None:
        """Restore the last value, which Govee cannot tell us."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.coordinator.auto_stop[self._device_id] = last.state == STATE_ON

    @property
    def is_on(self) -> bool:
        """Return whether Auto Stop is on."""
        return self.coordinator.auto_stop.get(self._device_id, False)

    async def _async_set(self, on: bool) -> None:
        previous = self.is_on
        self.coordinator.auto_stop[self._device_id] = on
        state = self.state_data
        if state is not None and state.target_temperature is not None:
            # Auto Stop only reaches the heater along with a target, so send
            # the current one again.
            unit = self.hass.config.units.temperature_unit
            target = TemperatureConverter.convert(
                state.target_temperature,
                UNIT_TO_HA.get(state.temperature_unit, UnitOfTemperature.FAHRENHEIT),
                unit,
            )
            try:
                await self.coordinator.async_set_target(
                    self.heater, round(target), unit
                )
            except Exception:
                self.coordinator.auto_stop[self._device_id] = previous
                raise
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the heater off once it reaches the target."""
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Keep the room at the target."""
        await self._async_set(False)
