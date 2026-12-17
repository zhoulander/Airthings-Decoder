
#!/usr/bin/env python3

import argparse
import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from bleak import BleakScanner
from HistoryStore import HistoryStore

from WaveMini import WaveMini
from WaveMiniConfig import config_to_dict as mini_config_to_dict
from WavePlus import WavePlus
from WavePlusConfig import config_to_dict as plus_config_to_dict

import logging
import sys
from logging.handlers import RotatingFileHandler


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

MAX_DEVICE_ATTEMPTS = 1
DEVICE_RETRY_DELAY = 5

LOG_DIR = PROJECT_DIR / "logs"
LOG_FILE = LOG_DIR / "querywave.log"

LOG_MAX_BYTES = 5 * 1024 * 1024  # 5 MB
LOG_BACKUP_COUNT = 5


class TeeStream:
    """Write to the original console and copy output to the log."""

    def __init__(self, stream, logger, level):
        self.stream = stream
        self.logger = logger
        self.level = level
        self.buffer = ""

    def write(self, text):
        written = self.stream.write(text)

        if isinstance(text, str):
            self.buffer += text

            while "\n" in self.buffer:
                line, self.buffer = self.buffer.split("\n", 1)
                self.logger.log(self.level, line)

        return written

    def flush(self):
        self.stream.flush()

        if self.buffer:
            self.logger.log(self.level, self.buffer)
            self.buffer = ""

    def isatty(self):
        return self.stream.isatty()

    def fileno(self):
        return self.stream.fileno()

    @property
    def encoding(self):
        return self.stream.encoding

    def __getattr__(self, name):
        return getattr(self.stream, name)


def configure_output_logging():
    """Capture stdout and stderr while preserving console output."""

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("querywave.output")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )

    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )

    logger.addHandler(handler)

    sys.stdout = TeeStream(sys.stdout, logger, logging.INFO)
    sys.stderr = TeeStream(sys.stderr, logger, logging.ERROR)

    print(f"File logging enabled: {LOG_FILE}")


def debug_print(verbose, *args, **kwargs):
    """Print diagnostic output only when verbose mode is enabled."""

    if verbose:
        print(*args, **kwargs)


def emit_event(event_data):
    """Emit a structured event for server.js to capture."""

    print(f"EVENT_JSON:{json.dumps(event_data)}", flush=True)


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


def load_registry():
    if not DEVICES_FILE.exists():
        raise FileNotFoundError(f"Device registry not found: {DEVICES_FILE}")

    with DEVICES_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_devices():
    return load_registry().get("devices", [])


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
    device_name = device_info.get("name", model_name)

    model_class = MODEL_CLASSES.get(model_name)

    if model_class is None:
        raise ValueError(f"Unsupported model: {model_name}")

    sensor = model_class(serial, mac)
    sensor.verbose = args.verbose

    print(f"\n{'=' * 55}")
    print(f"DEVICE: {device_name}")
    print(f"{'=' * 55}")
    print(f"Started: {attempt_started_at.isoformat(timespec='seconds')}")
    print(f"Serial:  {serial}")
    print(f"Model:   {model_name}")
    print(f"Address: {mac}")

    try:
        if args.scan_rssi:
            rssi = await get_device_rssi(mac)

            if rssi is not None:
                print(f"RSSI: {rssi} dBm")
            else:
                print("RSSI: Not detected during scan")

        print("\nConnecting...")
        await sensor.connect()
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
            debug_print(args.verbose, "Skipping device configuration.")

        print("\n========== ACP HISTORY ==========")
        await sensor.collect_acp()

        print("\n========== HISTORY ==========")

        if args.catchup:
            latest_block = sensor.get_latest_history_block()
            checkpoint = sensor.format_history_checkpoint(latest_block)

            if checkpoint is None:
                print("No existing history checkpoint. Starting initial catch-up...")
            else:
                print(f"Starting catch-up from checkpoint: {checkpoint}")

            await sensor.collect_history_since(block_id=checkpoint)

        elif args.full:
            print("Collecting full history...")
            await sensor.collect_history(full=True)

        else:
            print(f"Collecting last {args.hours} hours...")
            await sensor.collect_history(hours=args.hours)

        print(f"\n{device_name}: collection successful.")
        return True, None

    except Exception as error:
        error_message = f"{type(error).__name__}: {error}"
        print(f"\nFAILED: {error_message}")
        return False, error_message

    finally:
        debug_print(args.verbose, "\nDisconnecting...")

        try:
            await sensor.disconnect()
            debug_print(args.verbose, "Disconnected.")
        except Exception as error:
            print(f"Disconnect error: {type(error).__name__}: {error}")

        attempt_ended_at = datetime.now().astimezone()
        attempt_elapsed = time.perf_counter() - attempt_started_perf

        print(f"Attempt ended: {attempt_ended_at.isoformat(timespec='seconds')}")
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
        "--verbose",
        action="store_true",
        help="Show detailed BLE and diagnostic output.",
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
    print(f"Started: {run_started_at.isoformat(timespec='seconds')}")

    history_mode = (
        "Catch-up" if args.catchup
        else "Full" if args.full
        else f"{args.hours} hours"
    )

    print(f"History mode:    {history_mode}")
    print(f"Verbose logging: {'enabled' if args.verbose else 'disabled'}")

    debug_print(args.verbose, f"Device connect delay: {DEVICE_CONNECT_DELAY}s")
    debug_print(args.verbose, f"RSSI scan timeout: {RSSI_SCAN_TIMEOUT}s")

    registry = load_registry()

    storage_backend = str(
        registry.get("storage_backend", "json")
    ).strip().lower()

    database_path = registry.get("database_path")

    if database_path:
        database_path = Path(database_path)

        if not database_path.is_absolute():
            database_path = PROJECT_DIR / database_path

    HistoryStore.configure(
        backend=storage_backend,
        database_path=database_path,
    )

    print(f"Storage backend: {storage_backend.upper()}")

    debug_print(args.verbose, f"Database path: {database_path}")

    devices = registry.get("devices", [])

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

    print(f"Devices selected: {len(selected)}")

    if args.force:
        print("Force enabled: disabled devices are included")

    successful = 0
    failed_devices = []
    device_timings = []

    for index, device_info in enumerate(selected):
        if index > 0:
            debug_print(
                args.verbose,
                f"\nWaiting {DEVICE_CONNECT_DELAY} seconds for Bluetooth...",
            )
            await asyncio.sleep(DEVICE_CONNECT_DELAY)

        device_name = device_info.get("name", device_info.get("serial"))
        device_started_perf = time.perf_counter()

        last_error = None
        attempts_made = 0
        success = False

        # History collection can take up to 2400 seconds.
        # Allow additional time for connection, ACP, and synchronization.
        timeout_seconds = 2700 if (args.full or args.catchup) else 120

        debug_print(args.verbose, f"Query timeout: {timeout_seconds}s")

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
                error = (
                    f"TimeoutError: Query timed out after "
                    f"{timeout_seconds} seconds"
                )
                print(f"\nFAILED: {error}")

            error_type = (
                error.split(":", 1)[0]
                if error and ":" in error
                else None
            )

            # Keep structured events visible for the web collector.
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

        if not success:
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
            f"\n{device_name}: {device_elapsed:.1f}s total "
            f"({attempts_made} attempt(s))"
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
            f"{timing['elapsed_seconds']:.1f}s, "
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

        print(f"\nRun ended: {run_ended_at.isoformat(timespec='seconds')}")
        print(f"Total elapsed: {run_elapsed:.1f} seconds")


if __name__ == "__main__":
    configure_output_logging()
    asyncio.run(main())