import asyncio

from WaveMini import WaveMini
from WaveMiniConfig import update_config


async def main():
    device = WaveMini(
        "009661",
        "C5D87590-60CE-0A72-F5C5-C6FE5CA1F85B"
    )

    try:
        await device.connect()

        print()
        print("=" * 50)
        print("DEVICE INFORMATION")
        print("=" * 50)
        print(f"Model:       {device.model_name}")
        print(f"Model ID:    {device.model_id}")
        print(f"Serial:      {device.actual_serial}")
        print(f"BLE Address: {device.MacAddr}")
        print("=" * 50)
        print()

        # Live sensors
        print(await device.get_readings())

        # History catch-up
        latest_block = device.get_latest_history_block()
        checkpoint = device.format_history_checkpoint(latest_block)

        if checkpoint is None:
            print("No existing history checkpoint. Starting initial catch-up...")
        else:
            print(f"Starting catch-up from checkpoint: {checkpoint}")

        await device.collect_history_since(block_id=checkpoint)

        # History packet validation
        print("Valid packet:", device.is_valid_history_packet(bytes(205)))
        print("Short packet:", device.is_valid_history_packet(bytes(100)))
        print("Long packet:", device.is_valid_history_packet(bytes(206)))

        bad_count = bytearray(205)
        bad_count[3] = 13
        print("Invalid record count:", device.is_valid_history_packet(bad_count))

        # ACP
        await device.collect_acp()

        # Configuration
        print("\nCollecting configuration...")
        config = await device.collect_config()

        print("\nConfiguration object:")
        print(config)

        updated = update_config(
            config,
            voc_low=200,
            voc_high=2000
        )

        # Write and verify configuration
        # verified = await device.write_config_and_verify(updated)
        # print("\nVerified configuration:")
        # print(verified)

    finally:
        await device.disconnect()


asyncio.run(main())