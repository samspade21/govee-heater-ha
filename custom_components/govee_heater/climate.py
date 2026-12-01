"""Climate entity: one per Govee heater."""

from typing import Any, ClassVar

from homeassistant.components.climate import (
    ATTR_FAN_MODE,
    ATTR_HVAC_MODE,
    FAN_HIGH,
    FAN_LOW,
    FAN_MEDIUM,
    SWING_OFF,
    SWING_ON,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CAP_ON_OFF,
    CAP_TOGGLE,
    CAP_WORK_MODE,
    INSTANCE_OSCILLATION,
    INSTANCE_POWER,
    INSTANCE_SENSOR_TEMPERATURE,
    INSTANCE_TARGET_TEMPERATURE,
    INSTANCE_WORK_MODE,
    UNIT_TO_HA,
)
from .coordinator import GoveeHeaterConfigEntry, GoveeHeaterCoordinator
from .entity import GoveeHeaterEntity, async_add_heater_entities

PARALLEL_UPDATES = 1

# Fan levels Home Assistant has constants for, in the order Govee lists them.
FAN_MODES = (FAN_LOW, FAN_MEDIUM, FAN_HIGH)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GoveeHeaterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a climate entity for each heater."""
    async_add_heater_entities(
        entry,
        async_add_entities,
        lambda coordinator, device_id: [GoveeHeaterClimate(coordinator, device_id)],
    )


class GoveeHeaterClimate(GoveeHeaterEntity, ClimateEntity, RestoreEntity):
    """A Govee space heater."""

    _attr_name = None
    _attr_translation_key = "heater"
    _attr_hvac_modes: ClassVar[list[HVACMode]] = [HVACMode.OFF, HVACMode.HEAT]
    _attr_swing_modes: ClassVar[list[str]] = [SWING_ON, SWING_OFF]
    _attr_target_temperature_step = 1

    def __init__(self, coordinator: GoveeHeaterCoordinator, device_id: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, device_id)
        self._attr_unique_id = device_id
        heater = self.heater
        # Govee takes whole degrees in either unit, so work in the unit the
        # user sees and nothing is rounded twice.
        self._attr_native_temperature_unit = (
            coordinator.hass.config.units.temperature_unit
        )
        features = ClimateEntityFeature(0)
        if INSTANCE_POWER in heater.instances:
            features |= ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        if INSTANCE_TARGET_TEMPERATURE in heater.instances:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE
        if INSTANCE_OSCILLATION in heater.instances:
            features |= ClimateEntityFeature.SWING_MODE
        self._fan_modes = {
            name: heater.work_modes[name]
            for name in FAN_MODES
            if name in heater.work_modes
        }
        if INSTANCE_WORK_MODE in heater.instances and self._fan_modes:
            features |= ClimateEntityFeature.FAN_MODE
            self._attr_fan_modes = list(self._fan_modes)
        self._attr_supported_features = features
        self._attr_min_temp = self._from_celsius(heater.min_temp_c, round_up=True)
        self._attr_max_temp = self._from_celsius(heater.max_temp_c, round_up=False)

    async def async_added_to_hass(self) -> None:
        """Take back the heat level set before a restart; Govee reports a stale one."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None and (
            fan_mode := last.attributes.get(ATTR_FAN_MODE)
        ) in self._fan_modes:
            self.coordinator.async_restore_work_mode(
                self._device_id, self._fan_modes[fan_mode]
            )

    def _from_celsius(self, value: float, *, round_up: bool) -> float:
        """Convert a Celsius limit to a whole degree inside the range."""
        converted = TemperatureConverter.convert(
            value, UnitOfTemperature.CELSIUS, self.native_temperature_unit
        )
        whole = int(converted)
        if round_up and whole < converted:
            whole += 1
        return float(whole)

    def _to_display(self, value: float | None) -> float | None:
        """Convert a temperature Govee reported into the entity's unit."""
        state = self.state_data
        if value is None or state is None:
            return None
        unit = UNIT_TO_HA.get(state.temperature_unit, UnitOfTemperature.FAHRENHEIT)
        return round(
            TemperatureConverter.convert(value, unit, self.native_temperature_unit), 1
        )

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return heat while the heater is on."""
        if (state := self.state_data) is None or state.power is None:
            return None
        return HVACMode.HEAT if state.power else HVACMode.OFF

    @property
    def hvac_action(self) -> HVACAction | None:
        """Return off or heating; Govee does not report idle."""
        if (mode := self.hvac_mode) is None:
            return None
        return HVACAction.HEATING if mode is HVACMode.HEAT else HVACAction.OFF

    @property
    def native_current_temperature(self) -> float | None:
        """Return the room temperature the heater measures."""
        if INSTANCE_SENSOR_TEMPERATURE not in self.heater.instances:
            return None
        state = self.state_data
        return self._to_display(state.current_temperature if state else None)

    @property
    def native_target_temperature(self) -> float | None:
        """Return the target temperature."""
        state = self.state_data
        return self._to_display(state.target_temperature if state else None)

    @property
    def fan_mode(self) -> str | None:
        """Return the heat level."""
        if (state := self.state_data) is None:
            return None
        return next(
            (
                name
                for name, value in self._fan_modes.items()
                if value == state.work_mode
            ),
            None,
        )

    @property
    def swing_mode(self) -> str | None:
        """Return whether the heater oscillates."""
        if (state := self.state_data) is None or state.oscillation is None:
            return None
        return SWING_ON if state.oscillation else SWING_OFF

    async def _async_set_power(self, on: bool) -> None:
        await self.coordinator.async_control(
            self.heater, CAP_ON_OFF, INSTANCE_POWER, int(on), power=on
        )

    async def async_turn_on(self) -> None:
        """Turn the heater on."""
        await self._async_set_power(True)

    async def async_turn_off(self) -> None:
        """Turn the heater off."""
        await self._async_set_power(False)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Turn the heater on (heat) or off."""
        await self._async_set_power(hvac_mode == HVACMode.HEAT)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the target temperature, and the mode if one is given."""
        if (hvac_mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            await self.async_set_hvac_mode(hvac_mode)
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.coordinator.async_set_target(
                self.heater, round(temperature), self.native_temperature_unit
            )

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set the heat level."""
        value = self._fan_modes[fan_mode]
        await self.coordinator.async_control(
            self.heater,
            CAP_WORK_MODE,
            INSTANCE_WORK_MODE,
            {"workMode": value, "modeValue": 0},
            work_mode=value,
        )

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        """Turn oscillation on or off."""
        on = swing_mode == SWING_ON
        await self.coordinator.async_control(
            self.heater, CAP_TOGGLE, INSTANCE_OSCILLATION, int(on), oscillation=on
        )
