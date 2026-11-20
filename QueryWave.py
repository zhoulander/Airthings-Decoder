
import argparse
import asyncio
import json
from WaveMiniConfig import config_to_dict as mini_config_to_dict
from WavePlusConfig import config_to_dict as plus_config_to_dict
from datetime import datetime, timezone
from bleak import BleakScanner
from pathlib import Path

from WaveMini import WaveMini
from WavePlus import WavePlus


# --------------------------------------------------
# Configuration
# --------------------------------------------------

PROJECT_DIR = Path(__file__).resolve().parent
DEVICES_FILE = PROJECT_DIR / "devices.json"
CONFIG_FILE = PROJECT_DIR / "server_config.json"

MODEL_CLASSES = {
    "WaveMini": WaveMini,
    "WavePlus": WavePlus,
}

DEFAULT_HISTORY_HOURS = 3

# Defaults; overridden by server_config.json
RSSI_SCAN_TIMEOUT = 5
DEVICE_CONNECT_DELAY = 5


def load_config():
    defaults = {
        "history_hours": DEFAULT_HISTORY_HOURS,
        "device_connect_delay_seconds": DEVICE_CONNECT_DELAY,
        "rssi_scan_timeout_seconds": RSSI_SCAN_TIMEOUT,
    }

    if not CONFIG_FILE.exists():
        print("Config not found; using defaults.")
        return defaults

    try:
        with CONFIG_FILE.open("r") as f:
            config = json.load(f)

        for key, default in defaults.items():
            value = config.get(key, default)

            try:
                value = float(value)
                if value < 0:
                    raise ValueError
                defaults[key] = value
            except (TypeError, ValueError):
                print(f"Invalid config value for {key}; using {default}.")

    except (OSError, json.JSONDecodeError) as e:
        print(f"Could not read server_config.json: {e}")
        print("Using defaults.")

    return defaults

# --------------------------------------------------
# Device registry
# --------------------------------------------------

def load_devices():

    if not DEVICES_FILE.exists():
        raise FileNotFoundError(
            f"Device registry not found: {DEVICES_FILE}"
        )

    with DEVICES_FILE.open("r") as f:
        registry = json.load(f)

    return registry.get("devices", [])

def save_device_config(serial, config_data):

    with DEVICES_FILE.open("r") as f:
        registry = json.load(f)

    for device in registry.get("devices", []):

        if str(device.get("serial")) == str(serial):

            device["config"] = config_data
            device["config_updated"] = (
                datetime.now(timezone.utc).isoformat()
            )

            temp_file = DEVICES_FILE.with_suffix(".tmp")

            with temp_file.open("w") as f:
                json.dump(registry, f, indent=4)
                f.write("\n")

            temp_file.replace(DEVICES_FILE)

            print(f"Saved configuration for device {serial}.")
            return

    raise ValueError(f"Device {serial} not found in devices.json")

def select_devices(devices, serial=None, model=None):

    selected = devices

    if serial:
        selected = [
            device for device in selected
            if str(device.get("serial")) == str(serial)
        ]

    if model:
        selected = [
            device for device in selected
            if device.get("model") == model
        ]

    return selected


# --------------------------------------------------
# Query device
# --------------------------------------------------

async def query_device(device_info, args):

    serial = str(device_info["serial"])
    model_name = device_info["model"]
    mac = device_info["mac"]

    model_class = MODEL_CLASSES.get(model_name)

    if model_class is None:
        raise ValueError(f"Unsupported model: {model_name}")

    sensor = model_class(serial, mac)
    connected = False

    print()
    print("=" * 55)
    print(f"DEVICE: {device_info.get('name', model_name)}")
    print("=" * 55)
    print(f"Serial:  {serial}")
    print(f"Model:   {model_name}")
    print(f"Model ID: {device_info.get('model_id')}")
    print(f"Address: {mac}")

    try:

        # ------------------------------------------
        # Connect
        # ------------------------------------------
        rssi = await get_device_rssi(mac)

        if rssi is not None:
            print(f"RSSI:    {rssi} dBm")
        else:
            print("RSSI:    Not detected during scan")

        print("\nConnecting...")

        await sensor.connect()
        connected = True

        print("Connected.")

        # ------------------------------------------
        # Live readings
        # ------------------------------------------

        print("\n========== LIVE READINGS ==========")

        await sensor.get_readings()

        # ------------------------------------------
        # Device configuration
        # ------------------------------------------

        print("\n========== DEVICE CONFIGURATION ==========")

        config = await sensor.collect_config()

        if model_class is WaveMini:
            config_data = mini_config_to_dict(config)
        else:
            config_data = plus_config_to_dict(config)

        save_device_config(serial, config_data)

        # ------------------------------------------
        # Collect history
        # ------------------------------------------

        print("\n========== HISTORY ==========")

        if args.full:
            print("Collecting 'full' history...")
            await sensor.collect_history(full=True)
        else:
            print(f"Collecting last {args.hours} hours...")
            await sensor.collect_history(hours=args.hours)

        # ------------------------------------------
        # ACP (Wave Mini only)
        # ------------------------------------------

        if model_class is WaveMini:

            print("\n========== ACP HISTORY ==========")

            await sensor.collect_acp()

    except Exception as e:

        print(
            f"\nFAILED: {type(e).__name__}: {repr(e)}"
        )

    finally:

        if connected:

            print("\nDisconnecting...")

            try:
                await sensor.disconnect()
                print("Disconnected.")

            except Exception as e:
                print(
                    f"Disconnect error: {type(e).__name__}: {repr(e)}"
                )

async def get_device_rssi(target_address):

    devices = await BleakScanner.discover(
        timeout=RSSI_SCAN_TIMEOUT,
        return_adv=True,
    )

    for address, (device, advertisement) in devices.items():

        if address.upper() == target_address.upper():
            return advertisement.rssi

    return None

# --------------------------------------------------
# Main
# --------------------------------------------------


async def main():

    global RSSI_SCAN_TIMEOUT, DEVICE_CONNECT_DELAY

    parser = argparse.ArgumentParser(
        description="Query registered Airthings Wave devices."
    )

    history = parser.add_mutually_exclusive_group()

    history.add_argument(
        "--hours",
        type=int,
        default=None,
        help="History window in hours (overrides server_config.json)."
    )

    history.add_argument(
        "--full",
        action="store_true",
        help="Collect all available history."
    )

    selection = parser.add_mutually_exclusive_group()

    selection.add_argument(
        "--serial",
        help="Query one specific device by serial number."
    )

    selection.add_argument(
        "--model",
        choices=MODEL_CLASSES.keys(),
        help="Query all devices of a specific model."
    )

    args = parser.parse_args()

    config = load_config()

    # Apply fleet-wide settings.
    RSSI_SCAN_TIMEOUT = config["rssi_scan_timeout_seconds"]
    DEVICE_CONNECT_DELAY = config["device_connect_delay_seconds"]

    # Explicit CLI hours override configured history hours.
    if not args.full:
        args.hours = (
            args.hours
            if args.hours is not None
            else int(config["history_hours"])
        )

    if args.hours is not None and args.hours <= 0:
        parser.error("--hours must be greater than zero")

    print("=" * 55)
    print("AIRTHINGS QUERY")
    print("=" * 55)
    print(f"History hours:       {'Full' if args.full else args.hours}")
    print(f"Device connect delay: {DEVICE_CONNECT_DELAY}s")
    print(f"RSSI scan timeout:    {RSSI_SCAN_TIMEOUT}s")

    devices = load_devices()

    selected = select_devices(
        devices,
        serial=args.serial,
        model=args.model
    )

    selected = [
        device for device in selected
        if device.get("enabled", True) is not False
    ]

    if not selected:
        print("No enabled matching devices found in devices.json.")
        return

    print(f"Registered devices: {len(devices)}")
    print(f"Enabled devices selected: {len(selected)}")

    successful = 0

    for index, device_info in enumerate(selected):

        if index > 0:
            print(
                f"\nWaiting {DEVICE_CONNECT_DELAY} seconds for Bluetooth..."
            )
            await asyncio.sleep(DEVICE_CONNECT_DELAY)

        print(f"\nQuerying {device_info.get('name')}...")
        await query_device(device_info, args)
        successful += 1

    print()
    print("=" * 55)
    print("QUERY COMPLETE")
    print("=" * 55)
    print(f"Devices processed: {successful}")


if __name__ == "__main__":
    asyncio.run(main())


