"""Data update coordinator for the Govee Space Heater integration."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .api import GoveeAuthError, GoveeClient, GoveeError, GoveeRateLimitError
from .const import (
    CAP_TEMPERATURE,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DEVICE_LIST_INTERVAL,
    DOMAIN,
    INSTANCE_TARGET_TEMPERATURE,
    POLL_REQUEST_BUDGET,
    RATE_LIMIT_BACKOFF,
    UNIT_CELSIUS,
    UNIT_FAHRENHEIT,
    UNIT_TO_HA,
)
from .models import Heater, HeaterState

_LOGGER = logging.getLogger(__name__)


type GoveeHeaterConfigEntry = ConfigEntry[GoveeHeaterCoordinator]


@dataclass(frozen=True, slots=True)
class GoveeHeaterData:
    """Everything the coordinator knows after a refresh."""

    heaters: dict[str, Heater]
    # None for a heater whose state could not be read this time.
    states: dict[str, HeaterState | None]


def _update_failed(err: GoveeError) -> Exception:
    """Translate a client error into what the coordinator should raise."""
    if isinstance(err, GoveeAuthError):
        return ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="auth_failed"
        )
    retry_after = None
    if isinstance(err, GoveeRateLimitError):
        # Out of daily quota: polling on schedule would only keep it empty.
        retry_after = err.retry_after or RATE_LIMIT_BACKOFF
    return UpdateFailed(
        translation_domain=DOMAIN,
        translation_key="update_failed",
        translation_placeholders={"error": str(err)},
        retry_after=retry_after,
    )


def min_scan_interval(heater_count: int) -> int:
    """Return the shortest poll interval that stays within Govee's daily limit."""
    return -(-heater_count * 86400 // POLL_REQUEST_BUDGET)


class GoveeHeaterCoordinator(DataUpdateCoordinator[GoveeHeaterData]):
    """Poll every heater on one Govee account."""

    config_entry: GoveeHeaterConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: GoveeHeaterConfigEntry,
        client: GoveeClient,
    ) -> None:
        """Initialize the coordinator."""
        self._scan_interval: int = config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=self._scan_interval),
            always_update=False,
        )
        self.client = client
        # Auto Stop is write-only, so the switch entity owns its value.
        self.auto_stop: dict[str, bool] = {}
        # Govee accepts heat level changes but keeps reporting the old level,
        # so a level set here wins until the reported level itself changes.
        self._set_work_mode: dict[str, int] = {}
        self._reported_work_mode: dict[str, int | None] = {}
        self._heaters: dict[str, Heater] = {}
        self._heaters_read_at: datetime | None = None
        # Heaters whose last read failed, to log the change only once.
        self._unreadable: set[str] = set()

    async def _async_update_data(self) -> GoveeHeaterData:
        """Fetch the device list now and then, and every heater's state."""
        try:
            await self._async_refresh_heaters()
            heaters = list(self._heaters.values())
            results = await self.client.async_get_states(
                [(heater.sku, heater.device_id) for heater in heaters]
            )
        except GoveeError as err:
            raise _update_failed(err) from err

        states: dict[str, HeaterState | None] = {}
        errors: list[GoveeError] = []
        for heater, result in zip(heaters, results, strict=True):
            if isinstance(result, GoveeError):
                if heater.device_id not in self._unreadable:
                    _LOGGER.warning(
                        "Could not read heater %s: %s", heater.label, result
                    )
                    self._unreadable.add(heater.device_id)
                errors.append(result)
                states[heater.device_id] = None
            else:
                if heater.device_id in self._unreadable:
                    _LOGGER.info("Heater %s can be read again", heater.label)
                    self._unreadable.discard(heater.device_id)
                states[heater.device_id] = self._with_set_work_mode(
                    heater.device_id, HeaterState.from_api(result)
                )
        if heaters and len(errors) == len(heaters):
            raise _update_failed(
                next(
                    (e for e in errors if isinstance(e, GoveeRateLimitError)),
                    errors[0],
                )
            )
        return GoveeHeaterData(heaters=dict(self._heaters), states=states)

    async def _async_refresh_heaters(self) -> None:
        """Read the device list when it is due, keeping the last good one."""
        now = dt_util.utcnow()
        if (
            self._heaters_read_at is not None
            and now - self._heaters_read_at < DEVICE_LIST_INTERVAL
        ):
            return
        try:
            devices = await self.client.async_get_devices()
        except GoveeAuthError:
            raise
        except GoveeError as err:
            if not self._heaters:
                raise
            # The heaters we know can still be polled; try the list next time.
            _LOGGER.debug("Could not refresh the device list: %s", err)
            return
        heaters = {
            heater.device_id: heater
            for raw in devices
            if (heater := Heater.from_api(raw)) is not None
        }
        if not heaters and self._heaters:
            # Far more likely a hiccup than every heater being removed.
            _LOGGER.debug("Govee listed no heaters; keeping the known ones")
            return
        self._heaters = heaters
        self._heaters_read_at = now
        interval = max(self._scan_interval, min_scan_interval(len(heaters)))
        if interval != self._scan_interval:
            _LOGGER.warning(
                "Polling %s heaters every %s s would exceed Govee's daily request "
                "limit; polling every %s s instead",
                len(heaters),
                self._scan_interval,
                interval,
            )
        self.update_interval = timedelta(seconds=interval)

    def _with_set_work_mode(self, device_id: str, state: HeaterState) -> HeaterState:
        """Keep a level set from Home Assistant over a stale reported one."""
        reported = state.work_mode
        if reported is None:
            # Missing from this answer says nothing about a change elsewhere.
            if device_id in self._set_work_mode:
                return replace(state, work_mode=self._set_work_mode[device_id])
            return state
        previous = self._reported_work_mode.get(device_id, reported)
        self._reported_work_mode[device_id] = reported
        if device_id not in self._set_work_mode:
            return state
        if reported != previous:
            # Changed elsewhere, such as the Govee app; believe it.
            del self._set_work_mode[device_id]
            return state
        return replace(state, work_mode=self._set_work_mode[device_id])

    @callback
    def async_restore_work_mode(self, device_id: str, work_mode: int) -> None:
        """Take back a level set before a restart, unless it changed since."""
        state = self.data.states.get(device_id)
        if state is None or device_id in self._set_work_mode:
            return
        self._set_work_mode[device_id] = work_mode
        if state.work_mode != work_mode:
            self.data.states[device_id] = replace(state, work_mode=work_mode)
            self.async_update_listeners()

    async def async_control(
        self,
        heater: Heater,
        cap_type: str,
        instance: str,
        value: Any,
        **changes: Any,
    ) -> None:
        """Send a command, then show its effect without waiting for a poll."""
        try:
            await self.client.async_control(
                heater.sku, heater.device_id, cap_type, instance, value
            )
        except GoveeError as err:
            if isinstance(err, GoveeAuthError):
                self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        if "work_mode" in changes:
            self._set_work_mode[heater.device_id] = changes["work_mode"]
        state = self.data.states.get(heater.device_id)
        if state is not None and changes:
            self.async_set_updated_data(
                replace(
                    self.data,
                    states={
                        **self.data.states,
                        heater.device_id: replace(state, **changes),
                    },
                )
            )

    async def async_set_target(
        self, heater: Heater, temperature: int, unit: str
    ) -> None:
        """Send a whole-degree target in ``unit``, with the heater's Auto Stop."""
        govee_unit = (
            UNIT_CELSIUS if unit == UnitOfTemperature.CELSIUS else UNIT_FAHRENHEIT
        )
        changes: dict[str, Any] = {}
        if (state := self.data.states.get(heater.device_id)) is not None:
            # Keep the state in the unit Govee reports, which the room
            # temperature shares.
            changes["target_temperature"] = TemperatureConverter.convert(
                temperature,
                unit,
                UNIT_TO_HA.get(state.temperature_unit, UnitOfTemperature.FAHRENHEIT),
            )
        await self.async_control(
            heater,
            CAP_TEMPERATURE,
            INSTANCE_TARGET_TEMPERATURE,
            {
                "temperature": temperature,
                "unit": govee_unit,
                "autoStop": int(self.auto_stop.get(heater.device_id, False)),
            },
            **changes,
        )

    async def async_resend_target(self, heater: Heater) -> None:
        """Send the current target again, so a new Auto Stop reaches the heater.

        The target is sent in whichever unit it is a whole number in, so the
        setpoint itself does not move.
        """
        state = self.data.states.get(heater.device_id)
        if state is None or state.target_temperature is None:
            return
        reported_unit = UNIT_TO_HA.get(
            state.temperature_unit, UnitOfTemperature.FAHRENHEIT
        )
        target = state.target_temperature
        candidates = [(target, reported_unit)] + [
            (TemperatureConverter.convert(target, reported_unit, other), other)
            for other in (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT)
            if other != reported_unit
        ]
        value, unit = next(
            ((v, u) for v, u in candidates if abs(v - round(v)) < 0.05),
            candidates[0],
        )
        await self.async_set_target(heater, round(value), unit)
