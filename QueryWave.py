
import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
import time

from bleak import BleakScanner

from WaveMini import WaveMini
from WaveMiniConfig import config_to_dict as mini_config_to_dict
from WavePlus import WavePlus
from WavePlusConfig import config_to_dict as plus_config_to_dict


PROJECT_DIR = Path(__file__).resolve().parent
DEVICES_FILE = PROJECT_DIR / "devices.json"
CONFIG_FILE = PROJECT_DIR / "server_config.json"

MODEL_CLASSES = {
    "WaveMini": WaveMini,
    "WavePlus": WavePlus,
}

DEFAULT_HISTORY_HOURS = 3
RSSI_SCAN_TIMEOUT = 5
DEVICE_CONNECT_DELAY = 5

MAX_DEVICE_ATTEMPTS = 3
DEVICE_RETRY_DELAY = 5

def emit_event(event_data):
    """Emit a structured event for server.js to capture."""
    print(
        f"EVENT_JSON:{json.dumps(event_data)}",
        flush=True,
    )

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
        with CONFIG_FILE.open("r") as file:
            config = json.load(file)

        for key, default in defaults.items():
            try:
                value = float(config.get(key, default))
                if value < 0:
                    raise ValueError
                defaults[key] = value
            except (TypeError, ValueError):
                print(f"Invalid config value for {key}; using {default}.")

    except (OSError, json.JSONDecodeError) as error:
        print(f"Could not read server_config.json: {error}")
        print("Using defaults.")

    return defaults


def load_devices():
    if not DEVICES_FILE.exists():
        raise FileNotFoundError(f"Device registry not found: {DEVICES_FILE}")

    with DEVICES_FILE.open("r") as file:
        registry = json.load(file)

    return registry.get("devices", [])


def save_device_config(serial, config_data):
    with DEVICES_FILE.open("r") as file:
        registry = json.load(file)

    for device in registry.get("devices", []):
        if str(device.get("serial")) != str(serial):
            continue

        device["config"] = config_data
        device["config_updated"] = datetime.now(timezone.utc).isoformat()

        temp_file = DEVICES_FILE.with_suffix(".tmp")
        with temp_file.open("w") as file:
            json.dump(registry, file, indent=4)
            file.write("\n")

        temp_file.replace(DEVICES_FILE)
        print(f"Saved configuration for device {serial}.")
        return

    raise ValueError(f"Device {serial} not found in devices.json")


def select_devices(devices, serial=None, model=None):
    if serial:
        devices = [
            device for device in devices
            if str(device.get("serial")) == str(serial)
        ]

    if model:
        devices = [
            device for device in devices
            if device.get("model") == model
        ]

    return devices


async def get_device_rssi(target_address):
    devices = await BleakScanner.discover(
        timeout=RSSI_SCAN_TIMEOUT,
        return_adv=True,
    )

    for address, (_, advertisement) in devices.items():
        if address.upper() == target_address.upper():
            return advertisement.rssi

    return None


async def query_device(device_info, args):
    attempt_started_at = datetime.now().astimezone()
    attempt_started_perf = time.perf_counter()

    serial = str(device_info["serial"])
    model_name = device_info["model"]
    mac = device_info["mac"]

    model_class = MODEL_CLASSES.get(model_name)
    if model_class is None:
        raise ValueError(f"Unsupported model: {model_name}")

    sensor = model_class(serial, mac)

    print(f"\n{'=' * 55}")
    print(f"DEVICE: {device_info.get('name', model_name)}")
    print(f"{'=' * 55}")
    print(
        "Attempt started: "
        f"{attempt_started_at.isoformat(timespec='seconds')}"
    )
    print(f"Serial:  {serial}")
    print(f"Model:   {model_name}")
    print(f"Model ID: {device_info.get('model_id')}")
    print(f"Address: {mac}")

    try:
        if args.scan_rssi:
            rssi = await get_device_rssi(mac)
            print(f"RSSI:    {rssi} dBm" if rssi is not None else
                  "RSSI:    Not detected during scan")
        else:
            print("RSSI:    Scan skipped.")

        print("\nConnecting...")
        await sensor.connect()
        await sensor.connect(
            verify_identity=(
                not (
                    model_class is WaveMini
                    and args.skip_mini_connect_verification
                )
            )
        )
        print("Connected.")

        if args.include_config:
            print("\n========== DEVICE CONFIGURATION ==========")
            config = await sensor.collect_config()

            config_data = (
                mini_config_to_dict(config)
                if model_class is WaveMini
                else plus_config_to_dict(config)
            )
            save_device_config(serial, config_data)
        else:
            print("\nSkipping device configuration.")

        print("\n========== ACP HISTORY ==========")
       # await sensor.collect_acp()

        print("\n========== HISTORY ==========")

        if args.catchup:
            latest_block = sensor.get_latest_history_block()
            checkpoint = sensor.format_history_checkpoint(latest_block)

            if checkpoint is None:
                print("No existing history checkpoint. Starting initial catch-up...")
            else:
                print(f"Starting catch-up from checkpoint: {checkpoint}")

            await sensor.collect_history_since(
                block_id=checkpoint,
            )

        elif args.full:
            print("Collecting full history...")
            await sensor.collect_history(full=True)

        else:
            print(f"Collecting last {args.hours} hours...")
            await sensor.collect_history(hours=args.hours)


        return True, None

    except Exception as error:
        error_message = f"{type(error).__name__}: {error}"
        print(f"\nFAILED: {error_message}")
        return False, error_message

    finally:
        print("\nDisconnecting...")
        try:
            await sensor.disconnect()
            print("Disconnected.")
        except Exception as error:
            print(f"Disconnect error: {type(error).__name__}: {error}")

        attempt_ended_at = datetime.now().astimezone()
        attempt_elapsed = time.perf_counter() - attempt_started_perf
        print(
            "Attempt ended:   "
            f"{attempt_ended_at.isoformat(timespec='seconds')}"
        )
        print(f"Attempt elapsed: {attempt_elapsed:.3f} seconds")


async def _main(run_started_at):
    global RSSI_SCAN_TIMEOUT, DEVICE_CONNECT_DELAY

    parser = argparse.ArgumentParser(
        description="Query registered Airthings Wave devices."
    )

    history = parser.add_mutually_exclusive_group()
    history.add_argument(
        "--hours",
        type=int,
        help="History window in hours (overrides server_config.json).",
    )
    history.add_argument(
        "--full",
        action="store_true",
        help="Collect all available history.",
    )
    history.add_argument(
        "--catchup",
        action="store_true",
        help="Retrieve history since the latest locally stored block.",
    )

    parser.add_argument(
        "--include-config",
        action="store_true",
        help="Include device configuration collection.",
    )

    parser.add_argument(
        "--scan-rssi",
        action="store_true",
        help="Scan for device RSSI before connecting.",
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="Include disabled devices in the selected query.",
    )

    parser.add_argument(
        "--skip-mini-connect-verification",
        action="store_true",
        help=(
            "For Wave Mini only, skip the startup serial read and "
            "model/sensor characteristic checks."
        ),
    )

    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--serial",
        help="Query one device by serial number.",
    )
    selection.add_argument(
        "--model",
        choices=MODEL_CLASSES.keys(),
        help="Query all devices of a specific model.",
    )

    args = parser.parse_args()
    config = load_config()

    RSSI_SCAN_TIMEOUT = config["rssi_scan_timeout_seconds"]
    DEVICE_CONNECT_DELAY = config["device_connect_delay_seconds"]

    if not args.full and not args.catchup:
        args.hours = (
            args.hours
            if args.hours is not None
            else int(config["history_hours"])
        )

    if args.hours is not None and args.hours <= 0:
        parser.error("--hours must be greater than zero")

    print(f"\n{'=' * 55}")
    print("AIRTHINGS QUERY")
    print(f"{'=' * 55}")
    print(
        "Started local: "
        f"{run_started_at.isoformat(timespec='seconds')}"
    )
    print(
        "Started UTC:   "
        f"{run_started_at.astimezone(timezone.utc).isoformat(timespec='seconds')}"
    )
    history_mode = (
        "Catch-up" if args.catchup
        else "Full" if args.full
        else f"{args.hours} hours"
    )
    print(f"History mode:         {history_mode}")

    print(f"Device connect delay: {DEVICE_CONNECT_DELAY}s")
    print(f"RSSI scan timeout:    {RSSI_SCAN_TIMEOUT}s")

    devices = load_devices()
    selected = select_devices(
        devices,
        serial=args.serial,
        model=args.model,
    )
    if not args.force:
        selected = [
            device for device in selected
            if device.get("enabled", True) is not False
        ]

    if not selected:
        print(
            "No matching devices found in devices.json."
            if args.force
            else "No enabled matching devices found in devices.json."
        )
        return

    print(f"Registered devices:      {len(devices)}")
    print(f"Enabled devices selected: {len(selected)}")
    print(f"Devices selected:         {len(selected)}")
    if args.force:
        print("Force enabled:            disabled devices are included")

    successful = 0
    failed_devices = []
    device_timings = []

    for index, device_info in enumerate(selected):
        if index > 0:
            print(f"\nWaiting {DEVICE_CONNECT_DELAY} seconds for Bluetooth...")
            await asyncio.sleep(DEVICE_CONNECT_DELAY)

        device_name = device_info.get("name", device_info.get("serial"))
        device_started_perf = time.perf_counter()
        last_error = None
        attempts_made = 0
        # History collection has its own timeout of up to 2400 seconds.
        # Leave room for connection, sync-state, and ACP operations too.
        timeout_seconds = 2700 if (args.full or args.catchup) else 120
        print(f"Query timeout: {timeout_seconds}s")

        for attempt in range(1, MAX_DEVICE_ATTEMPTS + 1):
            attempts_made = attempt
            print(
                f"\nQuerying {device_name} "
                f"(attempt {attempt}/{MAX_DEVICE_ATTEMPTS})..."
            )

            try:
                success, error = await asyncio.wait_for(
                    query_device(device_info, args),
                    timeout=timeout_seconds,
                )
            except asyncio.TimeoutError:
                success = False
                error = f"TimeoutError: Query timed out after {timeout_seconds} seconds"
                print(f"\nFAILED: {error}")

            # Emit a structured event for server.js.
            error_type = (
                error.split(":", 1)[0]
                if error and ":" in error
                else None
            )

            emit_event({
                "event": "device_attempt",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "device": device_name,
                "serial": str(device_info.get("serial")),
                "model": device_info.get("model"),
                "model_id": device_info.get("model_id"),
                "attempt": attempt,
                "max_attempts": MAX_DEVICE_ATTEMPTS,
                "success": success,
                "error_type": error_type,
                "error": error,
            })

            if success:
                successful += 1

                if attempt > 1:
                    print(f"\n{device_name} recovered on attempt {attempt}.")

                break

            last_error = error

            if attempt < MAX_DEVICE_ATTEMPTS:
                print(
                    f"\n{device_name} failed. "
                    f"Retrying in {DEVICE_RETRY_DELAY} seconds..."
                )
                await asyncio.sleep(DEVICE_RETRY_DELAY)

        else:
            failed_devices.append({
                "name": device_name,
                "serial": device_info.get("serial"),
                "error": last_error,
            })

        device_elapsed = time.perf_counter() - device_started_perf
        device_timings.append({
            "name": device_name,
            "serial": str(device_info.get("serial")),
            "attempts": attempts_made,
            "success": success,
            "elapsed_seconds": device_elapsed,
        })
        print(
            f"\n{device_name} total time across {attempts_made} "
            f"attempt(s): {device_elapsed:.3f} seconds"
        )

    print(f"\n{'=' * 55}")
    print("QUERY COMPLETE")
    print(f"{'=' * 55}")
    print(f"Devices successful: {successful}")
    print(f"Devices failed:     {len(failed_devices)}")

    print("\nDEVICE TIMING SUMMARY")
    print("-" * 55)
    for timing in device_timings:
        result = "success" if timing["success"] else "failed"
        print(
            f"{timing['name']} ({timing['serial']}): "
            f"{timing['elapsed_seconds']:.3f}s total, "
            f"{timing['attempts']} attempt(s), {result}"
        )

    if failed_devices:
        print("\nFAILED DEVICES:")

        for device in failed_devices:
            print(f"\n  Device: {device['name']}")
            print(f"  Serial: {device['serial']}")
            print(f"  Error:  {device['error']}")

        raise SystemExit(1)


async def main():
    run_started_at = datetime.now().astimezone()
    run_started_perf = time.perf_counter()

    try:
        await _main(run_started_at)
    finally:
        run_ended_at = datetime.now().astimezone()
        run_elapsed = time.perf_counter() - run_started_perf
        print(
            "\nRun ended local: "
            f"{run_ended_at.isoformat(timespec='seconds')}"
        )
        print(
            "Run ended UTC:   "
            f"{run_ended_at.astimezone(timezone.utc).isoformat(timespec='seconds')}"
        )
        print(f"Total elapsed:   {run_elapsed:.3f} seconds")


if __name__ == "__main__":
    asyncio.run(main())