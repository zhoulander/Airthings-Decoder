
import asyncio
import json
from pathlib import Path

from bleak import BleakScanner, BleakClient

from WaveMini import WaveMini
from WavePlus import WavePlus


# --------------------------------------------------
# Configuration
# --------------------------------------------------

AIRTHINGS_COMPANY_ID = 0x0334

DEVICES_FILE = Path("devices.json")
SCAN_TIMEOUT = 60
CONNECT_TIMEOUT = 15

VERIFY_CONNECTION = False

MODEL_CLASSES = [
    WaveMini,
    WavePlus,
]




# --------------------------------------------------
# Device registry
# --------------------------------------------------

def load_registry():
    if not DEVICES_FILE.exists():
        return {"devices": []}

    with DEVICES_FILE.open("r") as f:
        return json.load(f)


def save_device(device_info):
    registry = load_registry()
    devices = registry.setdefault("devices", [])

    existing = next(
        (
            device for device in devices
            if str(device.get("serial")) == device_info["serial"]
        ),
        None,
    )

    if existing:
        # Update hardware metadata without overwriting user settings.
        existing["model"] = device_info["model"]
        existing["model_id"] = device_info["model_id"]
        existing["mac"] = device_info["mac"]

        # Only assign a default name if one doesn't exist.
        if not existing.get("name"):
            existing["name"] = device_info["name"]

        print(f"Updated existing device: {device_info['serial']}")

    else:
        devices.append(device_info)
        print(f"Added new device: {device_info['serial']}")

    with DEVICES_FILE.open("w") as f:
        json.dump(registry, f, indent=4)

    print(f"Registry saved: {DEVICES_FILE}")

# --------------------------------------------------
# Advertisement decoding
# --------------------------------------------------

def is_airthings(advertisement):
    return AIRTHINGS_COMPANY_ID in advertisement.manufacturer_data


def get_serial(advertisement):
    data = advertisement.manufacturer_data.get(AIRTHINGS_COMPANY_ID)

    if data is None or len(data) < 4:
        return None

    # First four bytes contain model ID + serial.
    # The serial is the final six decimal digits.
    combined_id = int.from_bytes(data[:4], byteorder="little")

    return f"{combined_id % 1_000_000:06d}"


# --------------------------------------------------
# Model identification
# --------------------------------------------------

def identify_model_from_name(device):
    name = (device.name or "").lower()

    if "wave mini" in name:
        return WaveMini

    if "wave+" in name:
        return WavePlus

    return None


async def identify_model(client):
    available_uuids = {
        characteristic.uuid.lower()
        for service in client.services
        for characteristic in service.characteristics
    }

    for model_class in MODEL_CLASSES:
        sensor_uuid = model_class.Sensors.CHARACTERISTIC_UUID.lower()

        if sensor_uuid in available_uuids:
            return model_class

    return None


# --------------------------------------------------
# Device discovery
# --------------------------------------------------

async def identify_device(device, advertisement):

    serial = get_serial(advertisement)

    if serial is None:
        return

    print()
    print("=" * 50)
    print("AIRTHINGS DEVICE DETECTED")
    print("=" * 50)
    print(f"Serial:  {serial}")
    print(f"Address: {device.address}")
    print(f"Name:    {device.name}")
    print(f"RSSI:    {advertisement.rssi} dBm")

    model_class = identify_model_from_name(device)

    if model_class is None:
        print("Could not identify model from advertisement.")
        return

    print(f"Model:    {model_class.MODEL_NAME}")
    print(f"Model ID: {model_class.MODEL_ID}")

    if VERIFY_CONNECTION:
        try:
            async with BleakClient(device, timeout=CONNECT_TIMEOUT) as client:
                print("Connected. Verifying model...")

                verified_model = await identify_model(client)

                if verified_model != model_class:
                    print("Model verification failed.")
                    return

                print("Model verified.")

        except Exception as e:
            print(f"Verification failed: {type(e).__name__}: {repr(e)}")
            return

    device_info = {
        "serial": serial,
        "model": model_class.__name__,
        "model_id": model_class.MODEL_ID,
        "mac": device.address,
        "name": model_class.MODEL_NAME,
    }

    save_device(device_info)

# --------------------------------------------------
# Main scanner
# --------------------------------------------------

async def main():

    print("Scanning for Airthings devices...")
    print(f"Scan duration: {SCAN_TIMEOUT} seconds")

    devices = await BleakScanner.discover(
        timeout=SCAN_TIMEOUT,
        return_adv=True,
    )

    found = False
    processed = set()

    for address, (device, advertisement) in devices.items():

        if not is_airthings(advertisement):
            continue

        serial = get_serial(advertisement)

        if serial is None or serial in processed:
            continue

        processed.add(serial)
        found = True

        await identify_device(device, advertisement)

    if not found:
        print("No Airthings devices found.")

    print()
    print("Discovery complete.")


if __name__ == "__main__":
    asyncio.run(main())
