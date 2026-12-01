"""Constants for the Govee Space Heater integration."""

from datetime import timedelta
from typing import Final

from homeassistant.const import UnitOfTemperature

DOMAIN: Final = "govee_heater"
MANUFACTURER: Final = "Govee"

API_BASE: Final = "https://openapi.api.govee.com/router/api/v1"

DEVICE_TYPE_HEATER: Final = "devices.types.heater"

# Capability types and instances, as the Govee Open API names them.
CAP_ONLINE: Final = "devices.capabilities.online"
CAP_ON_OFF: Final = "devices.capabilities.on_off"
CAP_TOGGLE: Final = "devices.capabilities.toggle"
CAP_TEMPERATURE: Final = "devices.capabilities.temperature_setting"
CAP_WORK_MODE: Final = "devices.capabilities.work_mode"
CAP_PROPERTY: Final = "devices.capabilities.property"

INSTANCE_ONLINE: Final = "online"
INSTANCE_POWER: Final = "powerSwitch"
INSTANCE_OSCILLATION: Final = "oscillationToggle"
INSTANCE_TARGET_TEMPERATURE: Final = "targetTemperature"
INSTANCE_WORK_MODE: Final = "workMode"
INSTANCE_SENSOR_TEMPERATURE: Final = "sensorTemperature"

UNIT_CELSIUS: Final = "Celsius"
UNIT_FAHRENHEIT: Final = "Fahrenheit"
UNIT_TO_HA: Final = {
    UNIT_CELSIUS: UnitOfTemperature.CELSIUS,
    UNIT_FAHRENHEIT: UnitOfTemperature.FAHRENHEIT,
}

# What the H7130 advertises; used when a device leaves the range out.
DEFAULT_MIN_TEMP_C: Final = 5
DEFAULT_MAX_TEMP_C: Final = 30

CONF_SCAN_INTERVAL: Final = "scan_interval"
# Govee allows 10,000 requests per key per day. Each heater costs one request
# per poll, so 60 s is 1,440 a day per heater.
DEFAULT_SCAN_INTERVAL: Final = 60
MIN_SCAN_INTERVAL: Final = 30
MAX_SCAN_INTERVAL: Final = 3600

# Requests a day the poll may use, leaving room for commands and the device
# list within Govee's 10,000.
POLL_REQUEST_BUDGET: Final = 8000
# Wait before polling again after a rate limit that gave no Retry-After.
RATE_LIMIT_BACKOFF: Final = 900

# How often the device list is read again to pick up added or removed heaters.
DEVICE_LIST_INTERVAL: Final = timedelta(hours=6)
