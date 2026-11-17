
#!/usr/bin/env python3

import asyncio
from bleak import BleakScanner

from WaveGeneric import WaveGeneric


async def main():

    print("Scanning for Airthings advertisements for 60 seconds...")
    print()

    discovered = await BleakScanner.discover(
        timeout=60.0,
        return_adv=True
    )

    identified_devices = {}

    for address, (device, advertisement) in discovered.items():

        manufacturer_data = advertisement.manufacturer_data

        if 0x0334 not in manufacturer_data:
            continue

        payload = manufacturer_data[0x0334]

        print("=" * 65)
        print(f"Address: {address}")
        print(f"Advertised name: {device.name or advertisement.local_name}")
        print(f"RSSI: {advertisement.rssi} dB")
        print(f"Manufacturer payload: {payload.hex(' ')}")

        try:
            identity = await WaveGeneric.identify_device(address)

            print("GATT identification: SUCCESS")
            print(f"Model: {identity['model']}")
            print(f"Model ID: {identity['model_id']}")
            print(f"Actual serial: {identity['serial']}")

            key = (
                identity["model_id"],
                identity["serial"]
            )

            if key not in identified_devices:
                identified_devices[key] = {
                    "model": identity["model"],
                    "model_id": identity["model_id"],
                    "serial": identity["serial"],
                    "addresses": set(),
                }

            identified_devices[key]["addresses"].add(address)

        except Exception as exc:
            print("GATT identification: FAILED")
            print(f"Reason: {exc}")

    print()
    print("=" * 65)
    print("IDENTIFIED AIRTHINGS DEVICES")
    print("=" * 65)

    for key, info in sorted(identified_devices.items()):

        print()
        print(f"Model: {info['model']}")
        print(f"Model ID: {info['model_id']}")
        print(f"Serial: {info['serial']}")
        print("BLE addresses:")

        for address in sorted(info["addresses"]):
            print(f"  {address}")

    print()
    print(f"Unique devices identified: {len(identified_devices)}")
    print("Scan complete.")


if __name__ == "__main__":
    asyncio.run(main())
