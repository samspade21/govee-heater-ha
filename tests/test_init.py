"""Tests for setup, polling and device housekeeping."""

from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import WebSocketGenerator

from custom_components.govee_heater.const import (
    DEVICE_LIST_INTERVAL,
    DOMAIN,
    RATE_LIMIT_BACKOFF,
)

from .conftest import DEN, OFFICE, FakeGovee, advance, heater_device, initial_state

POLL = timedelta(seconds=60)
NEW = "AA:BB:CC:DD:EE:FF:00:03"


async def test_setup_and_unload(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee
) -> None:
    assert setup_entry.state is ConfigEntryState.LOADED
    # One device list plus one state per heater; the lamp is never read.
    assert govee.requests == ["/user/devices", "/device/state", "/device/state"]
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert setup_entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_bad_key_starts_reauth(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    govee.api_key = "revoked"
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]


async def test_setup_retries_when_govee_is_down(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    govee.fail("devices", 503)
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_polls_state(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee, freezer
) -> None:
    govee.states[OFFICE]["powerSwitch"] = 0
    await advance(hass, freezer, POLL)
    assert hass.states.get("climate.office_heater").state == "off"
    # The device list is not read on every poll.
    assert govee.requests.count("/user/devices") == 1


async def test_one_heater_failing(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee, freezer
) -> None:
    govee.fail(OFFICE, 500)
    await advance(hass, freezer, POLL)
    assert hass.states.get("climate.office_heater").state == STATE_UNAVAILABLE
    assert hass.states.get("climate.den_heater").state == "heat"

    govee.failures.clear()
    await advance(hass, freezer, POLL)
    assert hass.states.get("climate.office_heater").state == "heat"


async def test_all_heaters_failing(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee, freezer
) -> None:
    govee.fail("state", 500)
    await advance(hass, freezer, POLL)
    assert hass.states.get("climate.office_heater").state == STATE_UNAVAILABLE
    assert hass.states.get("climate.den_heater").state == STATE_UNAVAILABLE


async def test_rate_limited_backs_off(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee, freezer
) -> None:
    """Out of quota with no Retry-After: wait before polling again."""
    govee.fail("state", 429)
    await advance(hass, freezer, POLL)
    assert hass.states.get("climate.office_heater").state == STATE_UNAVAILABLE

    govee.failures.clear()
    polled = govee.requests.count("/device/state")
    await advance(hass, freezer, POLL * 5)
    assert govee.requests.count("/device/state") == polled
    await advance(hass, freezer, timedelta(seconds=RATE_LIMIT_BACKOFF))
    assert govee.requests.count("/device/state") > polled
    assert hass.states.get("climate.office_heater").state == "heat"


async def test_one_heater_rate_limited_keeps_others(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee, freezer
) -> None:
    govee.fail(OFFICE, 429)
    await advance(hass, freezer, POLL)
    assert hass.states.get("climate.office_heater").state == STATE_UNAVAILABLE
    assert hass.states.get("climate.den_heater").state == "heat"


async def test_unreadable_heater_logged_once(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    govee: FakeGovee,
    freezer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    govee.fail(OFFICE, 500)
    await advance(hass, freezer, POLL)
    await advance(hass, freezer, POLL)
    assert caplog.text.count("Could not read heater") == 1
    govee.failures.clear()
    await advance(hass, freezer, POLL)
    assert "can be read again" in caplog.text
    # Logs name heaters by model and ID suffix, never by their given name.
    assert "Office Heater" not in caplog.text


async def test_poll_interval_raised_for_many_heaters(
    hass: HomeAssistant,
    govee: FakeGovee,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Ten heaters every 60 s would be 14,400 requests a day."""
    for n in range(3, 11):
        device = f"AA:BB:CC:DD:EE:FF:00:{n:02d}"
        govee.devices.append(heater_device(device, f"Heater {n}"))
        govee.states[device] = initial_state()
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.runtime_data.update_interval == timedelta(seconds=108)
    assert "daily request limit" in caplog.text


async def test_heaters_added_and_removed(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    govee: FakeGovee,
    device_registry: dr.DeviceRegistry,
    freezer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    govee.devices = [
        heater_device(OFFICE, "Office Heater"),
        heater_device(NEW, "Attic Heater"),
    ]
    govee.states[NEW] = initial_state()
    await advance(hass, freezer, DEVICE_LIST_INTERVAL)

    assert hass.states.get("climate.attic_heater").state == "heat"
    assert hass.states.get("switch.attic_heater_auto_stop") is not None
    assert (
        device_registry.async_get_device_by_identifier(
            (DOMAIN, DEN), setup_entry.entry_id
        )
        is None
    )
    assert "will stop working" not in caplog.text
    assert (
        device_registry.async_get_device_by_identifier(
            (DOMAIN, OFFICE), setup_entry.entry_id
        )
        is not None
    )


async def test_empty_device_list_keeps_heaters_working(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    govee: FakeGovee,
    device_registry: dr.DeviceRegistry,
    freezer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    saved = govee.devices
    govee.devices = []
    await advance(hass, freezer, DEVICE_LIST_INTERVAL)
    assert device_registry.async_get_device_by_identifier(
        (DOMAIN, OFFICE), setup_entry.entry_id
    )
    assert hass.states.get("climate.office_heater").state == "heat"

    # The list is read again on the next poll, not six hours later.
    govee.devices = saved
    await advance(hass, freezer, POLL)
    assert govee.requests.count("/user/devices") == 3
    assert hass.states.get("climate.office_heater").state == "heat"
    assert "does not generate unique IDs" not in caplog.text


async def test_device_list_failure_keeps_polling(
    hass: HomeAssistant, setup_entry: MockConfigEntry, govee: FakeGovee, freezer
) -> None:
    govee.fail("devices", 503)
    govee.states[OFFICE]["powerSwitch"] = 0
    await advance(hass, freezer, DEVICE_LIST_INTERVAL)
    assert hass.states.get("climate.office_heater").state == "off"


async def test_remove_device_when_not_loaded(
    hass: HomeAssistant,
    govee: FakeGovee,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """A revoked key leaves the entry in setup error; removal must not crash."""
    config_entry.add_to_hass(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id, identifiers={(DOMAIN, OFFICE)}
    )
    govee.api_key = "revoked"
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": config_entry.entry_id,
            "device_id": device.id,
        }
    )
    assert (await client.receive_json())["success"]


async def test_remove_device(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    govee: FakeGovee,
    device_registry: dr.DeviceRegistry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    office = device_registry.async_get_device_by_identifier(
        (DOMAIN, OFFICE), setup_entry.entry_id
    )
    await client.send_json_auto_id(
        {
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": setup_entry.entry_id,
            "device_id": office.id,
        }
    )
    response = await client.receive_json()
    # Still on the account, so it would just come back.
    assert not response["success"]


async def test_remove_device_gone_from_account(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
    hass_ws_client: WebSocketGenerator,
) -> None:
    gone = device_registry.async_get_or_create(
        config_entry_id=setup_entry.entry_id, identifiers={(DOMAIN, NEW)}
    )
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": setup_entry.entry_id,
            "device_id": gone.id,
        }
    )
    assert (await client.receive_json())["success"]
