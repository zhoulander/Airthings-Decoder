
import asyncio

from WaveMini import WaveMini
from WaveMiniConfig import update_config


SERIAL = "009661"
BLE_ADDRESS = "C5D87590-60CE-0A72-F5C5-C6FE5CA1F85B"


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


def test_history_packets(device):
    print("\nHISTORY PACKET VALIDATION")

    tests = (
        ("Valid packet", bytes(205)),
        ("Short packet", bytes(100)),
        ("Long packet", bytes(206)),
    )

    for label, packet in tests:
        print(f"{label}: {device.is_valid_history_packet(packet)}")

    bad_count = bytearray(205)
    bad_count[3] = 13
    print(f"Invalid record count: {device.is_valid_history_packet(bad_count)}")


async def collect_configuration(device):
    print("\nCollecting configuration...")
    config = await device.collect_config()

    print("\nConfiguration:")
    print(config)

    return update_config(config, voc_low=200, voc_high=2000)


async def main():
    device = WaveMini(SERIAL, BLE_ADDRESS)

    try:
        await device.connect()
        await show_device_info(device)

        print(await device.get_readings())

        await collect_history(device)
        test_history_packets(device)

        await device.collect_acp()

        updated = await collect_configuration(device)

        # Write and verify configuration
        # verified = await device.write_config_and_verify(updated)
        # print("\nVerified configuration:")
        # print(verified)

    finally:
        await device.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
