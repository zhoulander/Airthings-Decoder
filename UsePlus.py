
import asyncio

from WavePlus import WavePlus
from WavePlusConfig import update_config


SERIAL = "008654"
BLE_ADDRESS = "124FB521-A83A-C0E8-A204-AB7093CCC90A"


def show_device_info(device):
    print("\n" + "=" * 50)
    print("DEVICE INFORMATION")
    print("=" * 50)

    for label, value in (
        ("Model", device.model_name),
        ("Model ID", device.model_id),
        ("Serial", device.actual_serial),
        ("BLE Address", device.MacAddr),
    ):
        print(f"{label:<12} {value}")

    print("=" * 50)


async def collect_history(device):
    latest_block = device.get_latest_history_block()
    checkpoint = device.format_history_checkpoint(latest_block)

    if checkpoint is None:
        print("No existing history checkpoint. Starting initial catch-up...")
    else:
        print(f"Starting catch-up from checkpoint: {checkpoint}")

    await device.collect_history_since(block_id=checkpoint)


async def collect_configuration(device):
    print("\nCollecting configuration...")
    config = await device.collect_config()

    print("\nConfiguration:")
    print(config)

    return update_config(
        config,
        radon_low=100,
        radon_high=200,
    )


async def main():
    device = WavePlus(SERIAL, BLE_ADDRESS)

    try:
        await device.connect()
        show_device_info(device)

        # Live sensors
        print(await device.get_readings())

        # History catch-up
        await collect_history(device)

        # ACP
        await device.collect_acp()

        # Configuration
        updated = await collect_configuration(device)

        # Write and verify configuration
        # verified = await device.write_config_and_verify(updated)
        # print("\nVerified configuration:")
        # print(verified)

    finally:
        await device.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
