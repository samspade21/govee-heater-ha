"""Tests for parsing devices and states."""

from custom_components.govee_heater.models import Heater, HeaterState

from .conftest import OFFICE, heater_device, initial_state


def test_heater_from_api() -> None:
    heater = Heater.from_api(heater_device(OFFICE, "Office Heater"))
    assert heater is not None
    assert heater.device_id == OFFICE
    assert heater.name == "Office Heater"
    assert heater.min_temp_c == 5
    assert heater.max_temp_c == 30
    assert heater.work_modes == {"low": 1, "medium": 2, "high": 3}
    assert "oscillationToggle" in heater.instances


def test_heater_from_api_rejects_other_devices() -> None:
    assert (
        Heater.from_api({"type": "devices.types.light", "device": "x", "sku": "y"})
        is None
    )
    assert Heater.from_api({"type": "devices.types.heater", "sku": "y"}) is None
    assert Heater.from_api({"type": "devices.types.heater", "device": "x"}) is None


def test_heater_from_api_defaults() -> None:
    heater = Heater.from_api(
        {
            "type": "devices.types.heater",
            "device": "x",
            "sku": "H9999",
            "capabilities": [
                {
                    "type": "devices.capabilities.temperature_setting",
                    "instance": "targetTemperature",
                    "parameters": {
                        "fields": [
                            {"fieldName": "temperature", "range": {"min": 9, "max": 3}}
                        ]
                    },
                },
                "junk",
            ],
        }
    )
    assert heater is not None
    assert heater.name == "H9999"
    assert (heater.min_temp_c, heater.max_temp_c) == (5, 30)
    assert heater.work_modes == {}


def test_state_from_api() -> None:
    caps = [
        {"instance": key, "state": {"value": value}}
        for key, value in initial_state().items()
    ]
    state = HeaterState.from_api([*caps, {"instance": "x"}, {"state": {}}])
    assert state == HeaterState(
        online=True,
        power=True,
        oscillation=False,
        target_temperature=68,
        current_temperature=64,
        temperature_unit="Fahrenheit",
        work_mode=1,
    )


def test_state_from_api_tolerates_garbage() -> None:
    state = HeaterState.from_api(
        [
            {"instance": "powerSwitch", "state": {"value": ""}},
            {"instance": "targetTemperature", "state": {"value": "hot"}},
            {"instance": "sensorTemperature", "state": {"value": True}},
            {"instance": "workMode", "state": {"value": {"workMode": True}}},
        ]
    )
    assert state == HeaterState()
