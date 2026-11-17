import asyncio

async def main():
    device = WaveMini("009661")

    try:
        await device.connect()
        await device.read()
        print(device.sensors.sensor_data)
    finally:
        await device.disconnect()

asyncio.run(main())