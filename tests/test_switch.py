"""Tests for the Auto Stop switch."""

from homeassistant.components.climate import (
    DOMAIN as CLIMATE_DOMAIN,
    SERVICE_SET_TEMPERATURE,
)
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    mock_restore_cache,
    mock_restore_cache_with_extra_data,
)

from .conftest import OFFICE, FakeGovee

SWITCH = "switch.office_heater_auto_stop"


async def switch(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call(
        SWITCH_DOMAIN, service, {ATTR_ENTITY_ID: SWITCH}, blocking=True
    )


async def test_defaults_to_maintain(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    state = hass.states.get(SWITCH)
    assert state.state == STATE_OFF
    assert state.attributes["assumed_state"] is True


async def test_turn_on_resends_target(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee
) -> None:
    await switch(hass, SERVICE_TURN_ON)
    # Resent as Govee reports it, so nothing is rounded.
    assert govee.controls == [
        (
            OFFICE,
            "targetTemperature",
            {"temperature": 68, "unit": "Fahrenheit", "autoStop": 1},
        )
    ]
    assert hass.states.get(SWITCH).state == STATE_ON

    await hass.services.async_call(
        CLIMATE_DOMAIN,
        SERVICE_SET_TEMPERATURE,
        {ATTR_ENTITY_ID: "climate.office_heater", ATTR_TEMPERATURE: 23},
        blocking=True,
    )
    assert govee.controls[-1][2]["autoStop"] == 1

    await switch(hass, SERVICE_TURN_OFF)
    assert govee.controls[-1] == (
        OFFICE,
        "targetTemperature",
        {"temperature": 23, "unit": "Celsius", "autoStop": 0},
    )


async def test_failure_reverts(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee
) -> None:
    govee.fail("control", 500)
    with pytest.raises(HomeAssistantError):
        await switch(hass, SERVICE_TURN_ON)
    assert hass.states.get(SWITCH).state == STATE_OFF


async def test_without_target_only_remembers(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    del govee.states[OFFICE]["targetTemperature"]
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    await switch(hass, SERVICE_TURN_ON)
    assert govee.controls == []
    assert hass.states.get(SWITCH).state == STATE_ON


@pytest.mark.parametrize("last", [STATE_ON, STATE_OFF])
async def test_restores_last_value(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry, last: str
) -> None:
    mock_restore_cache(hass, [State(SWITCH, last)])
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == last
    assert config_entry.runtime_data.auto_stop[OFFICE] is (last == STATE_ON)


@pytest.mark.parametrize(
    ("target", "sent"),
    [
        # 71 F is 21.7 C: resending in Celsius would move the setpoint.
        (71, {"temperature": 71, "unit": "Fahrenheit"}),
        # 16 C set in the Govee app reads back as 60.8 F.
        (60.8, {"temperature": 16, "unit": "Celsius"}),
    ],
)
async def test_resend_keeps_setpoint(
    hass: HomeAssistant,
    govee: FakeGovee,
    config_entry: MockConfigEntry,
    target: float,
    sent: dict,
) -> None:
    govee.states[OFFICE]["targetTemperature"]["targetTemperature"] = target
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    await switch(hass, SERVICE_TURN_ON)
    assert govee.controls == [(OFFICE, "targetTemperature", {**sent, "autoStop": 1})]


async def test_restores_through_unavailable(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    """Shut down while the heater was unavailable: the value is still kept."""
    mock_restore_cache_with_extra_data(
        hass, [(State(SWITCH, STATE_UNAVAILABLE), {"auto_stop": True})]
    )
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == STATE_ON


async def test_unavailable_state_without_extra_data_is_ignored(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    mock_restore_cache(hass, [State(SWITCH, STATE_UNAVAILABLE)])
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert OFFICE not in config_entry.runtime_data.auto_stop
    assert hass.states.get(SWITCH).state == STATE_OFF
