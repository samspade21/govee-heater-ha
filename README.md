# Govee Space Heater for Home Assistant

A custom integration that controls Govee space heaters (tested with the
**H7130**) through the Govee cloud API. Add your API key and every heater on
the account shows up as a climate entity.

Govee heaters have no local (LAN) API, so this integration needs internet
access. It polls; there is no push from Govee.

## What you get

Per heater, one device with:

| Entity | Controls |
|---|---|
| Climate | On/off (`heat`/`off`), target temperature, heat level as fan mode (`low`/`medium`/`high`), oscillation as swing mode (`on`/`off`), room temperature |
| Switch: *Auto stop* | On: heater turns off when it reaches the target. Off (default): it keeps the room at the target ("Maintain") |

Features are built from what each heater advertises, so other Govee heaters
that use the same capabilities should work too. Reports for other models are
welcome.

Heaters added to or removed from the Govee account are picked up within six
hours (or right away after reloading the integration).

### Limitations

- **Auto stop is write-only.** Govee never reports it, so the switch shows the
  last value set from Home Assistant (marked as assumed state). It is sent
  along with every target temperature change.
- **The thermostat toggle is not exposed.** Its state always reads empty, and
  toggling it resets the target temperature to 71 °F.
- **Heat level does not read back.** The heater changes level, but Govee
  keeps reporting the old one. Home Assistant keeps showing the level you set
  until the reported level changes (for example from the Govee app). A change
  made on the heater itself may not show up.
- No heating/idle status: Govee doesn't say whether the heater is heating or
  holding at the target, so the climate entity doesn't report an action.
- Govee reports temperatures in Fahrenheit; they are converted to your Home
  Assistant unit. Targets are whole degrees in your unit.

## Installation

### HACS

1. HACS → ⋮ → **Custom repositories** → add
   `https://github.com/samspade21/govee-heater-ha`, category **Integration**.
2. Install **Govee Space Heater** and restart Home Assistant.

### Manual

Copy `custom_components/govee_heater` into your Home Assistant
`config/custom_components/` folder and restart.

## Setup

1. Get an API key: in the Govee Home app go to **Profile → Settings → Apply
   for API Key**. Govee emails it to you. See
   [Govee's developer docs](https://developer.govee.com/reference/apply-you-govee-api-key).
2. **Settings → Devices & services → Add integration → Govee Space Heater**,
   paste the key.

If Govee stops accepting the key (for example after you request a new one),
Home Assistant asks for the new key. You can also change it any time with
**Reconfigure**. A new key must be for the same Govee account: a key whose
heaters don't match the ones already set up is refused. Add another account
as a separate entry.

### Options

- **Poll interval** (default 60 s). Govee allows **10,000 requests per day per
  key**. Each heater costs one request per poll: at 60 s that is 1,440 a day
  per heater. Commands you send count too. Intervals that would use more than
  8,000 requests a day are refused, and if heaters are added later the
  interval is raised automatically (with a warning in the log).
- If Govee reports the daily limit is used up, polling pauses for 15 minutes
  (or as long as Govee asks).

## Privacy

The API key is stored in Home Assistant and only sent to Govee. Diagnostics
redact the key, device IDs (which contain the MAC address) and device names.
Log messages name heaters by model and the last few characters of the device
ID, not by their name.

## Development

Uses [uv](https://docs.astral.sh/uv/) with a committed lockfile.

```sh
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run pytest
```

Check the client against your own account (read-only):

```sh
GOVEE_API_KEY=... uv run python -m scripts.smoke_test
```

API notes are in [docs/api.md](docs/api.md).

## License

MIT. Not affiliated with or endorsed by Govee.
