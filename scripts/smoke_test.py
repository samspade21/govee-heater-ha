"""Check the API client against a real Govee account, from the command line.

Run it from the repository root, inside the development virtualenv:

    GOVEE_API_KEY=... uv run python -m scripts.smoke_test

Only reads: lists the heaters on the account and prints what the integration
would parse from each one's state. The key is never printed; device IDs are
shortened.
"""

import asyncio
import os
import sys

import aiohttp

from custom_components.govee_heater.api import GoveeClient, GoveeError
from custom_components.govee_heater.models import Heater, HeaterState


async def main() -> int:
    """Print every heater and its state."""
    api_key = os.environ.get("GOVEE_API_KEY", "").strip()
    if not api_key:
        print("Set GOVEE_API_KEY first.")
        return 2
    async with aiohttp.ClientSession() as session:
        client = GoveeClient(session, api_key)
        try:
            devices = await client.async_get_devices()
        except GoveeError as err:
            print(f"Could not list devices: {err}")
            return 1
        heaters = [h for raw in devices if (h := Heater.from_api(raw))]
        print(f"{len(devices)} devices, {len(heaters)} heaters")
        for heater in heaters:
            print(f"  {heater.name} ({heater.sku}, ...{heater.device_id[-5:]})")
            print(f"    capabilities: {', '.join(sorted(heater.instances))}")
            print(f"    range: {heater.min_temp_c}-{heater.max_temp_c} C")
            print(f"    modes: {heater.work_modes}")
            try:
                state = HeaterState.from_api(
                    await client.async_get_state(heater.sku, heater.device_id)
                )
            except GoveeError as err:
                print(f"    state: unavailable ({err})")
                continue
            print(f"    state: {state}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
