import asyncio

from WavePlus import WavePlus
from WavePlusConfig import update_config


async def main():
    device = WavePlus(
        "008654",
        "124FB521-A83A-C0E8-A204-AB7093CCC90A"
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

        # ACP
        await device.collect_acp()

        # Configuration
        print("\nCollecting configuration...")
        config = await device.collect_config()

        print("\nConfiguration object:")
        print(config)

        updated = update_config(
            config,
            radon_low=100,
            radon_high=200
        )

        # Write and verify configuration
        # verified = await device.write_config_and_verify(updated)
        # print("\nVerified configuration:")
        # print(verified)

    finally:
        await device.disconnect()


asyncio.run(main())