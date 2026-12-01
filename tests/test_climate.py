"""Tests for the climate entity."""

from datetime import timedelta

from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_FAN_MODE,
    ATTR_FAN_MODES,
    ATTR_HVAC_ACTION,
    ATTR_HVAC_MODE,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_SWING_MODE,
    DOMAIN as CLIMATE_DOMAIN,
    SERVICE_SET_FAN_MODE,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_SWING_MODE,
    SERVICE_SET_TEMPERATURE,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    ATTR_TEMPERATURE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
import pytest
from pytest_homeassistant.common import MockConfigEntry, mock_restore_cache

from .conftest import DEN, OFFICE, FakeGovee, advance, heater_device

ENTITY = "climate.office_heater"


async def call(hass: HomeAssistant, service: str, **data) -> None:
    await hass.services.async_call(
        CLIMATE_DOMAIN, service, {ATTR_ENTITY_ID: ENTITY, **data}, blocking=True
    )


async def test_state_metric(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """Govee reports Fahrenheit; a metric install sees Celsius."""
    state = hass.states.get(ENTITY)
    assert state.state == HVACMode.HEAT
    # Govee cannot tell heating from holding at the target, so no guess.
    assert ATTR_HVAC_ACTION not in state.attributes
    assert state.attributes[ATTR_TEMPERATURE] == 20.0
    assert state.attributes[ATTR_CURRENT_TEMPERATURE] == 17.8
    assert state.attributes[ATTR_MIN_TEMP] == 5
    assert state.attributes[ATTR_MAX_TEMP] == 30
    assert state.attributes[ATTR_FAN_MODE] == "low"
    assert state.attributes[ATTR_FAN_MODES] == ["low", "medium", "high"]
    assert state.attributes[ATTR_SWING_MODE] == "off"
    assert state.attributes[ATTR_SUPPORTED_FEATURES] == (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.SWING_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )


async def test_state_fahrenheit(
    hass: HomeAssistant, config_entry: MockConfigEntry, govee: FakeGovee
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.attributes[ATTR_TEMPERATURE] == 68
    assert state.attributes[ATTR_CURRENT_TEMPERATURE] == 64
    assert state.attributes[ATTR_MIN_TEMP] == 41
    assert state.attributes[ATTR_MAX_TEMP] == 86

    await call(hass, SERVICE_SET_TEMPERATURE, **{ATTR_TEMPERATURE: 72})
    assert govee.controls[-1] == (
        OFFICE,
        "targetTemperature",
        {"temperature": 72, "unit": "Fahrenheit", "autoStop": 0},
    )
    assert hass.states.get(ENTITY).attributes[ATTR_TEMPERATURE] == 72


async def test_set_temperature_metric(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee
) -> None:
    await call(hass, SERVICE_SET_TEMPERATURE, **{ATTR_TEMPERATURE: 22.4})
    assert govee.controls == [
        (
            OFFICE,
            "targetTemperature",
            {"temperature": 22, "unit": "Celsius", "autoStop": 0},
        )
    ]
    state = hass.states.get(ENTITY)
    assert state.attributes[ATTR_TEMPERATURE] == 22
    # The room temperature keeps its own unit.
    assert state.attributes[ATTR_CURRENT_TEMPERATURE] == 17.8


async def test_set_temperature_with_mode(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee
) -> None:
    await call(
        hass,
        SERVICE_SET_TEMPERATURE,
        **{ATTR_TEMPERATURE: 21, ATTR_HVAC_MODE: HVACMode.OFF},
    )
    assert [c[1] for c in govee.controls] == ["powerSwitch", "targetTemperature"]
    assert hass.states.get(ENTITY).state == HVACMode.OFF


@pytest.mark.parametrize(
    ("service", "data", "control", "attribute"),
    [
        (SERVICE_TURN_OFF, {}, ("powerSwitch", 0), (None, HVACMode.OFF)),
        (SERVICE_TURN_ON, {}, ("powerSwitch", 1), (None, HVACMode.HEAT)),
        (
            SERVICE_SET_HVAC_MODE,
            {ATTR_HVAC_MODE: HVACMode.OFF},
            ("powerSwitch", 0),
            (None, HVACMode.OFF),
        ),
        (
            SERVICE_SET_FAN_MODE,
            {ATTR_FAN_MODE: "high"},
            ("workMode", {"workMode": 3, "modeValue": 0}),
            (ATTR_FAN_MODE, "high"),
        ),
        (
            SERVICE_SET_SWING_MODE,
            {ATTR_SWING_MODE: "on"},
            ("oscillationToggle", 1),
            (ATTR_SWING_MODE, "on"),
        ),
    ],
)
async def test_commands(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    govee: FakeGovee,
    service: str,
    data: dict,
    control: tuple,
    attribute: tuple,
) -> None:
    await call(hass, service, **data)
    assert govee.controls == [(OFFICE, *control)]
    state = hass.states.get(ENTITY)
    key, value = attribute
    assert (state.state if key is None else state.attributes[key]) == value


async def test_command_failure(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee
) -> None:
    govee.fail("control", 400)
    with pytest.raises(HomeAssistantError, match="did not accept"):
        await call(hass, SERVICE_TURN_OFF)
    assert hass.states.get(ENTITY).state == HVACMode.HEAT


async def test_command_auth_failure_starts_reauth(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee
) -> None:
    govee.api_key = "revoked"
    with pytest.raises(HomeAssistantError):
        await call(hass, SERVICE_TURN_OFF)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler("govee_heater")
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]


async def test_offline_is_unavailable(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    govee.states[OFFICE]["online"] = False
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).state == STATE_UNAVAILABLE
    assert hass.states.get("climate.den_heater").state == HVACMode.HEAT


async def test_unknown_values(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    govee.states[OFFICE] = {"online": True}
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(ENTITY)
    assert state.state == "unknown"
    assert state.attributes.get(ATTR_HVAC_ACTION) is None
    assert state.attributes[ATTR_FAN_MODE] is None
    assert state.attributes[ATTR_SWING_MODE] is None
    assert state.attributes[ATTR_TEMPERATURE] is None


async def test_features_follow_capabilities(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    """A heater without oscillation gets no swing control."""
    govee.devices[1] = heater_device(DEN, "Den Heater", oscillation=False)
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    features = hass.states.get("climate.den_heater").attributes[ATTR_SUPPORTED_FEATURES]
    assert not features & ClimateEntityFeature.SWING_MODE
    assert features & ClimateEntityFeature.FAN_MODE


async def test_heat_level_survives_stale_state(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee, freezer
) -> None:
    """Govee keeps reporting the old level after a change; keep ours."""
    await call(hass, SERVICE_SET_FAN_MODE, **{ATTR_FAN_MODE: "high"})
    await advance(hass, freezer, timedelta(seconds=60))
    assert hass.states.get(ENTITY).attributes[ATTR_FAN_MODE] == "high"

    # A change made elsewhere does show up in the reported level.
    govee.states[OFFICE]["workMode"] = {"workMode": 2, "modeValue": 0}
    await advance(hass, freezer, timedelta(seconds=60))
    assert hass.states.get(ENTITY).attributes[ATTR_FAN_MODE] == "medium"


async def test_command_not_applied(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee
) -> None:
    """A 200 whose capability status is not success is a failure."""
    govee.control_status = "failed"
    with pytest.raises(HomeAssistantError, match="did not accept"):
        await call(hass, SERVICE_SET_FAN_MODE, **{ATTR_FAN_MODE: "high"})
    assert hass.states.get(ENTITY).attributes[ATTR_FAN_MODE] == "low"


async def test_heat_level_restored_after_restart(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry, freezer
) -> None:
    mock_restore_cache(hass, [State(ENTITY, HVACMode.HEAT, {ATTR_FAN_MODE: "high"})])
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY).attributes[ATTR_FAN_MODE] == "high"
    await advance(hass, freezer, timedelta(seconds=60))
    assert hass.states.get(ENTITY).attributes[ATTR_FAN_MODE] == "high"


async def test_missing_level_keeps_override(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee, freezer
) -> None:
    await call(hass, SERVICE_SET_FAN_MODE, **{ATTR_FAN_MODE: "high"})
    del govee.states[OFFICE]["workMode"]
    await advance(hass, freezer, timedelta(seconds=60))
    govee.states[OFFICE]["workMode"] = {"workMode": 1, "modeValue": 0}
    await advance(hass, freezer, timedelta(seconds=60))
    assert hass.states.get(ENTITY).attributes[ATTR_FAN_MODE] == "high"


async def test_optimistic_state_matches_next_poll(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee, freezer
) -> None:
    await call(hass, SERVICE_TURN_OFF)
    await call(hass, SERVICE_SET_SWING_MODE, **{ATTR_SWING_MODE: "on"})
    await call(hass, SERVICE_SET_TEMPERATURE, **{ATTR_TEMPERATURE: 22})
    await call(hass, SERVICE_SET_FAN_MODE, **{ATTR_FAN_MODE: "medium"})
    before = hass.states.get(ENTITY)
    await advance(hass, freezer, timedelta(seconds=60))
    after = hass.states.get(ENTITY)
    assert after.state == before.state == HVACMode.OFF
    for key in (ATTR_SWING_MODE, ATTR_TEMPERATURE, ATTR_FAN_MODE):
        assert after.attributes[key] == before.attributes[key]
    assert after.attributes[ATTR_TEMPERATURE] == 22
