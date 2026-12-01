# Govee Open API notes (space heaters)

What this integration relies on, and what was observed on an H7130. IDs below
are invented.

Base URL `https://openapi.api.govee.com/router/api/v1`, header
`Govee-API-Key: <key>`. A wrong key gets HTTP 401 with an empty body.

## Endpoints

- `GET /user/devices` lists every device with its capabilities. Heaters have
  `"type": "devices.types.heater"`.
- `POST /device/state` with
  `{"requestId": "<uuid>", "payload": {"sku": "H7130", "device": "AA:BB:CC:DD:EE:FF:00:01"}}`
  returns `payload.capabilities[]`, each with `state.value`.
- `POST /device/control` with
  `{"requestId": "<uuid>", "payload": {"sku": ..., "device": ..., "capability": {"type": ..., "instance": ..., "value": ...}}}`.
  Success is `code: 200` and `capability.state.status: "success"`.

The device ID is eight bytes; the last six are the heater's MAC address.

## Capabilities (H7130)

| Type | Instance | Value | Notes |
|---|---|---|---|
| `devices.capabilities.online` | `online` | `true` / `false` | State only |
| `devices.capabilities.on_off` | `powerSwitch` | `1` / `0` | Verified: reads back |
| `devices.capabilities.toggle` | `oscillationToggle` | `1` / `0` | Verified: reads back |
| `devices.capabilities.toggle` | `thermostatToggle` | `1` / `0` | Always reads `""`; toggling resets the target to 71 °F. Not used |
| `devices.capabilities.temperature_setting` | `targetTemperature` | `{"temperature": 20, "unit": "Celsius", "autoStop": 0}` | Integer, range 5–30 °C. State reads `{"unit": "Fahrenheit", "targetTemperature": 68}`, always in Fahrenheit (16 °C read back as 60.8 °F) |
| ″ | ″ field `autoStop` | `1` Auto Stop / `0` Maintain | Write-only: never in state |
| `devices.capabilities.work_mode` | `workMode` | `{"workMode": 1\|2\|3, "modeValue": 0}` Low/Medium/High | Works on the heater (verified by eye), but state kept reporting the old value |
| `devices.capabilities.property` | `sensorTemperature` | e.g. `69.0` | State only; Fahrenheit |

## Limits

10,000 requests per day per key. No rate-limit headers were seen on normal
responses; HTTP 429 (and `code: 429` in the body) is treated as rate limiting,
honoring `Retry-After` when present.
