"""Parsed Govee heater devices and states.

Parsing is tolerant: anything missing or malformed becomes None rather than
an exception, because Govee adds and changes capabilities per model.
"""

from dataclasses import dataclass
from typing import Any

from .const import (
    CAP_TEMPERATURE,
    CAP_WORK_MODE,
    DEFAULT_MAX_TEMP_C,
    DEFAULT_MIN_TEMP_C,
    DEVICE_TYPE_HEATER,
    INSTANCE_ONLINE,
    INSTANCE_OSCILLATION,
    INSTANCE_POWER,
    INSTANCE_SENSOR_TEMPERATURE,
    INSTANCE_TARGET_TEMPERATURE,
    INSTANCE_WORK_MODE,
    UNIT_FAHRENHEIT,
)


def _field(capability: dict[str, Any], name: str) -> dict[str, Any]:
    """Return one field of a STRUCT capability's parameters."""
    parameters = capability.get("parameters")
    fields = parameters.get("fields") if isinstance(parameters, dict) else None
    for field in fields if isinstance(fields, list) else []:
        if isinstance(field, dict) and field.get("fieldName") == name:
            return field
    return {}


def _number(value: Any) -> float | None:
    """Return a number, or None for anything else (bools included)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _flag(value: Any) -> bool | None:
    """Turn a Govee 1/0 into a bool; an empty string means unknown."""
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    return None


@dataclass(frozen=True, slots=True)
class Heater:
    """A heater on the account, as ``/user/devices`` describes it."""

    device_id: str
    sku: str
    name: str
    instances: frozenset[str]
    min_temp_c: float
    max_temp_c: float
    # Lowercase mode name ("low") to the value Govee expects (1).
    work_modes: dict[str, int]

    @property
    def label(self) -> str:
        """Name the heater in logs without its user-given name."""
        return f"{self.sku} ...{self.device_id[-5:]}"

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> Heater | None:
        """Build a heater, or return None for other devices and bad entries."""
        device_id, sku = raw.get("device"), raw.get("sku")
        if raw.get("type") != DEVICE_TYPE_HEATER:
            return None
        if not isinstance(device_id, str) or not device_id:
            return None
        if not isinstance(sku, str) or not sku:
            return None
        capabilities = [
            cap for cap in raw.get("capabilities") or [] if isinstance(cap, dict)
        ]
        by_instance = {
            cap.get("instance"): cap
            for cap in capabilities
            if isinstance(cap.get("instance"), str)
        }

        min_temp, max_temp = DEFAULT_MIN_TEMP_C, DEFAULT_MAX_TEMP_C
        target = by_instance.get(INSTANCE_TARGET_TEMPERATURE)
        if target and target.get("type") == CAP_TEMPERATURE:
            span = _field(target, "temperature").get("range")
            if isinstance(span, dict):
                low, high = _number(span.get("min")), _number(span.get("max"))
                if low is not None and high is not None and low < high:
                    min_temp, max_temp = low, high

        work_modes: dict[str, int] = {}
        mode = by_instance.get(INSTANCE_WORK_MODE)
        if mode and mode.get("type") == CAP_WORK_MODE:
            for option in _field(mode, "workMode").get("options") or []:
                if (
                    isinstance(option, dict)
                    and isinstance(option.get("name"), str)
                    and isinstance(option.get("value"), int)
                ):
                    work_modes[option["name"].lower()] = option["value"]

        name = raw.get("deviceName")
        return cls(
            device_id=device_id,
            sku=sku,
            name=name if isinstance(name, str) and name else sku,
            instances=frozenset(by_instance),
            min_temp_c=min_temp,
            max_temp_c=max_temp,
            work_modes=work_modes,
        )


@dataclass(frozen=True, slots=True)
class HeaterState:
    """A heater's state, as ``/device/state`` reports it."""

    online: bool | None = None
    power: bool | None = None
    oscillation: bool | None = None
    target_temperature: float | None = None
    current_temperature: float | None = None
    # The unit Govee reports both temperatures in; seen as Fahrenheit even
    # after a target was set in Celsius.
    temperature_unit: str = UNIT_FAHRENHEIT
    work_mode: int | None = None

    @classmethod
    def from_api(cls, capabilities: list[dict[str, Any]]) -> HeaterState:
        """Build a state from the capability list."""
        values: dict[str, Any] = {}
        for cap in capabilities:
            state = cap.get("state")
            if isinstance(cap.get("instance"), str) and isinstance(state, dict):
                values[cap["instance"]] = state.get("value")

        target = values.get(INSTANCE_TARGET_TEMPERATURE)
        target = target if isinstance(target, dict) else {}
        unit = target.get("unit")
        mode = values.get(INSTANCE_WORK_MODE)
        mode = mode.get("workMode") if isinstance(mode, dict) else None
        return cls(
            online=_flag(values.get(INSTANCE_ONLINE)),
            power=_flag(values.get(INSTANCE_POWER)),
            oscillation=_flag(values.get(INSTANCE_OSCILLATION)),
            target_temperature=_number(target.get("targetTemperature")),
            current_temperature=_number(values.get(INSTANCE_SENSOR_TEMPERATURE)),
            temperature_unit=unit if isinstance(unit, str) else UNIT_FAHRENHEIT,
            work_mode=mode
            if isinstance(mode, int) and not isinstance(mode, bool)
            else None,
        )
