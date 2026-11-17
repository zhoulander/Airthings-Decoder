import asyncio

from WaveMini import WaveMini


async def main():
    mini = WaveMini(
        "009661",
        "C5D87590-60CE-0A72-F5C5-C6FE5CA1F85B"
    )

    try:
        await mini.connect()

        # Live sensors
        await mini.read()
        print(mini.sensors.sensor_data)

        # Three history blocks
        await mini.collect_history(requested_blocks=3)

        print("Valid packet:", mini.is_valid_history_packet(bytes(205)))
        print("Short packet:", mini.is_valid_history_packet(bytes(100)))
        print("Long packet:", mini.is_valid_history_packet(bytes(206)))

        bad_count = bytearray(205)
        bad_count[3] = 13
        print("Invalid record count:", mini.is_valid_history_packet(bad_count))
        
        # ACP poll
        await mini.collect_acp()

    finally:
        await mini.disconnect()


asyncio.run(main())