"""Tests for the config flow."""

from aiohttp import ClientError
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.govee_heater.config_flow import key_id
from custom_components.govee_heater.const import API_BASE, CONF_SCAN_INTERVAL, DOMAIN

from .conftest import API_KEY, FakeGovee, heater_device, initial_state

NEW_KEY = "11111111-test-key-1111-111111111111"


async def test_user_flow(hass: HomeAssistant, govee: FakeGovee) -> None:
    """A working key creates the entry; heaters are added without asking."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: f"  {API_KEY} "}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Govee Heaters"
    assert result["data"] == {CONF_API_KEY: API_KEY}
    assert result["result"].unique_id == key_id(API_KEY)
    assert len(hass.states.async_entity_ids("climate")) == 2


@pytest.mark.parametrize(
    ("setup", "error"),
    [
        (lambda g: setattr(g, "api_key", "other"), "invalid_auth"),
        (lambda g: g.fail("devices", 500), "unknown"),
        (lambda g: setattr(g, "devices", g.devices[2:]), "no_heaters"),
    ],
)
async def test_user_flow_errors_then_recovers(
    hass: HomeAssistant, govee: FakeGovee, setup, error: str
) -> None:
    saved = list(govee.devices)
    setup(govee)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={CONF_API_KEY: API_KEY}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    govee.api_key, govee.devices, govee.failures = API_KEY, saved, {}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: API_KEY}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_cannot_connect(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{API_BASE}/user/devices", exc=ClientError("boom"))
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={CONF_API_KEY: API_KEY}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_already_configured(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={CONF_API_KEY: API_KEY}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_flow(
    hass: HomeAssistant, govee: FakeGovee, setup_entry: MockConfigEntry
) -> None:
    govee.api_key = NEW_KEY
    result = await setup_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "wrong"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: NEW_KEY}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert setup_entry.data == {CONF_API_KEY: NEW_KEY}
    assert setup_entry.unique_id == key_id(NEW_KEY)


async def test_reconfigure_flow(
    hass: HomeAssistant, govee: FakeGovee, setup_entry: MockConfigEntry
) -> None:
    govee.api_key = NEW_KEY
    result = await setup_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: NEW_KEY}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert setup_entry.data == {CONF_API_KEY: NEW_KEY}


async def test_reconfigure_to_key_of_other_entry(
    hass: HomeAssistant, govee: FakeGovee, setup_entry: MockConfigEntry
) -> None:
    MockConfigEntry(
        domain=DOMAIN, unique_id=key_id(NEW_KEY), data={CONF_API_KEY: NEW_KEY}
    ).add_to_hass(hass)
    result = await setup_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: NEW_KEY}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert setup_entry.data == {CONF_API_KEY: API_KEY}


async def test_options_flow(
    hass: HomeAssistant, govee: FakeGovee, setup_entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 120}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup_entry.options == {CONF_SCAN_INTERVAL: 120}
    assert setup_entry.runtime_data.update_interval.total_seconds() == 120


async def test_reauth_with_no_heaters(
    hass: HomeAssistant, govee: FakeGovee, setup_entry: MockConfigEntry
) -> None:
    """A working key is accepted even while the account has no heaters."""
    govee.api_key = NEW_KEY
    govee.devices = govee.devices[2:]
    result = await setup_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: NEW_KEY}
    )
    assert result["reason"] == "reauth_successful"


@pytest.mark.parametrize("start", ["start_reauth_flow", "start_reconfigure_flow"])
async def test_new_key_for_other_account(
    hass: HomeAssistant, govee: FakeGovee, setup_entry: MockConfigEntry, start: str
) -> None:
    govee.api_key = NEW_KEY
    govee.devices = [heater_device("AA:BB:CC:DD:EE:FF:00:77", "Elsewhere")]
    govee.states["AA:BB:CC:DD:EE:FF:00:77"] = initial_state()
    result = await getattr(setup_entry, start)(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: NEW_KEY}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert setup_entry.data == {CONF_API_KEY: API_KEY}


async def test_options_flow_rejects_too_frequent(
    hass: HomeAssistant, govee: FakeGovee, config_entry: MockConfigEntry
) -> None:
    for n in range(3, 11):
        device = f"AA:BB:CC:DD:EE:FF:00:{n:02d}"
        govee.devices.append(heater_device(device, f"Heater {n}"))
        govee.states[device] = initial_state()
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["description_placeholders"] == {"heaters": "10", "shortest": "108"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 60}
    )
    assert result["errors"] == {CONF_SCAN_INTERVAL: "too_frequent"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 120}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
