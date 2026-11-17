
#!/usr/bin/env python3
"""Airthings Wave Mini device implementation."""

import asyncio
import json
import struct
from datetime import datetime, timezone
from pathlib import Path

from WaveGeneric import WaveGeneric


class WaveMini(WaveGeneric):

    # =======================================
    # Device characteristics
    # =======================================

    SENSOR_UUID = "b42e3b98-ade7-11e4-89d3-123b93f75cba"

    HISTORY_COMMAND_UUID = "b42e3ef4-ade7-11e4-89d3-123b93f75cba"
    HISTORY_DATA_UUID = "b42e41c4-ade7-11e4-89d3-123b93f75cba"
    HISTORY_PACKET_LENGTH = 205
    MAX_HISTORY_RECORDS = 12

    # =======================================
    # History protocol
    # =======================================

    MODE = 2
    HOURS = 168

    ROUTINE_PACKETS = 3
    FULL_PACKETS = 8192

    RECORD_OFFSET = 25
    RECORD_SIZE = 15
    MAX_RECORDS = 12

    # =======================================
    # ACP protocol
    # =======================================

    ACP_COMMAND = bytes([0x6D])
    ACP_RESPONSE_TIMEOUT = 15

    # =======================================
    # Storage
    # =======================================

    PROJECT_DIR = Path(__file__).resolve().parent

    HISTORY_FILE = PROJECT_DIR / "history_poc" / "history.json"
    ACP_FILE = PROJECT_DIR / "history_poc" / "acp_history.json"

    # =======================================
    # Sensor definitions
    # =======================================

    class Sensors(WaveGeneric.Sensors):

        NUMBER_OF_SENSORS = 3

        SENSOR_IDX_TEMPERATURE = 0
        SENSOR_IDX_HUMIDITY = 1
        SENSOR_IDX_VOC_LVL = 2

        SENSOR_UUID = "b42e3b98-ade7-11e4-89d3-123b93f75cba"

        def __init__(self):
            super().__init__()

            self.sensor_data = [None] * self.NUMBER_OF_SENSORS

            self.sensor_units = [
                "degC",
                "%rH",
                "ppb"
            ]

            self.sensor_names = [
                "Temperature",
                "Humidity",
                "VOC level"
            ]

            self.sensor_classes = [
                "temperature",
                "humidity",
                None
            ]

            self.sensor_format = "<HHHHHHLL"
            self.sensor_uuid = self.SENSOR_UUID

        def set(self, raw_data):

            self.sensor_version = raw_data[0]

            self.sensor_data[self.SENSOR_IDX_TEMPERATURE] = round(
                raw_data[1] / 100.0 - 273.15,
                2
            )

            self.sensor_data[self.SENSOR_IDX_HUMIDITY] = (
                raw_data[3] / 100.0
            )

            self.sensor_data[self.SENSOR_IDX_VOC_LVL] = (
                raw_data[4] * 1.0
            )

            return self.sensor_data

    # =======================================
    # General helpers
    # =======================================

    @staticmethod
    def timestamp():
        return datetime.now(timezone.utc).isoformat()

    # =======================================
    # History request builder
    # =======================================

    def build_history_request(self, requested_blocks):
        """Build the Wave Mini history request."""

        return struct.pack(
            "<BHHHH",
            0x01,
            self.MODE,
            requested_blocks - 1,
            self.HOURS,
            0
        )

    def is_history_complete_response(self, data, requested_blocks):
        """
        Wave Mini history completion response.

        The final two bytes contain the confirmed block count
        in big-endian order.
        """

        if len(data) < 4:
            return False

        response_count = int.from_bytes(data[-2:], "big")

        return response_count == requested_blocks

    def get_history_packet_identity(self, packet):
        """
        Identify a Wave Mini history block by its ID and timestamp.

        Block IDs can wrap, so the timestamp is also required.
        """

        packet = bytes(packet)

        if len(packet) < 8:
            return packet

        block_id = packet[0]
        block_timestamp = struct.unpack_from("<I", packet,4)[0]

        return (block_id, block_timestamp)

    def is_valid_history_packet(self, packet):
        """
        Validate a Wave Mini history packet.
        """
        if len(packet) != self.HISTORY_PACKET_LENGTH:
            return False

        record_count = packet[3]

        if record_count > self.MAX_HISTORY_RECORDS:
            return False

        return True

    # =======================================
    # History decoder
    # =======================================

    @classmethod
    def decode_history_block(cls, data):
        """Decode one 205-byte Wave Mini history packet."""

        data = bytes(data)

        if len(data) != cls.HISTORY_PACKET_LENGTH:
            raise ValueError(
                f"Unexpected packet length: {len(data)}"
            )

        block_id = data[0]
        count = min(data[3], cls.MAX_RECORDS)

        block_ts = struct.unpack_from("<I", data, 4)[0]

        block_time = datetime.fromtimestamp(
            block_ts,
            timezone.utc
        ).isoformat()

        records = []

        for index in range(count):

            pos = cls.RECORD_OFFSET + index * cls.RECORD_SIZE

            flag = data[pos]

            temp_raw, u1, rh_raw, voc, u2 = struct.unpack_from(
                "<HHHHH",
                data,
                pos + 1
            )

            counter = struct.unpack_from(
                "<I",
                data,
                pos + 11
            )[0]

            raw = data[
                pos:pos + cls.RECORD_SIZE
            ].hex(" ")

            records.append({
                "id": raw.replace(" ", ""),
                "block_id": block_id,
                "block_timestamp": block_ts,
                "block_time_utc": block_time,
                "index": index,
                "sample": index + 1,
                "temperature_c": round(
                    temp_raw / 100 - 273.15,
                    2
                ),
                "humidity_pct": round(
                    rh_raw / 100,
                    2
                ),
                "voc": voc,
                "flag": flag,
                "unknown1": u1,
                "pressure_hpa": u1 / 50.0,
                "unknown2": u2,
                "counter": counter,
                "raw_hex": raw
            })

        return {
            "block_id": block_id,
            "block_id_hex": f"0x{block_id:02x}",
            "block_timestamp": block_ts,
            "block_time_utc": block_time,
            "record_count": count,
            "header_status": data[24],
            "raw_hex": data.hex(" "),
            "records": records
        }

    # =======================================
    # History persistence
    # =======================================

    def merge_and_save_history(
        self,
        new_blocks,
        requested_packets,
        command_responses,
        history_file=None
    ):
        """Merge new history blocks into the existing Mini history."""

        history_file = Path(
            history_file or self.HISTORY_FILE
        )

        history_file.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        if history_file.exists():
            existing = json.loads(
                history_file.read_text()
            )
        else:
            existing = {
                "blocks": [],
                "records": []
            }

        # Block ID wraps, so timestamp is part of its identity.
        block_map = {
            f"{block['block_id']}:{block['block_timestamp']}": block
            for block in existing.get("blocks", [])
        }

        # Timestamp + record index identifies a record slot.
        record_map = {
            f"{record['block_timestamp']}:{record['index']}": record
            for record in existing.get("records", [])
        }

        for block in new_blocks:

            block_key = (
                f"{block['block_id']}:{block['block_timestamp']}"
            )

            block_map[block_key] = block

            for record in block["records"]:

                record_key = (
                    f"{record['block_timestamp']}:{record['index']}"
                )

                record_map[record_key] = record

        blocks = sorted(
            block_map.values(),
            key=lambda block: block["block_timestamp"]
        )

        records = sorted(
            record_map.values(),
            key=lambda record: (
                record["block_timestamp"],
                record["index"]
            )
        )

        result = {
            "device": {
                "name": "Airthings Wave Mini",
                "serial": self.SN,
                "address": self.MacAddr
            },
            "retrieval": {
                "last_fetched_at_utc": self.timestamp(),
                "mode": self.MODE,
                "hours_parameter": self.HOURS,
                "requested_blocks_per_poll": requested_packets,
                "last_poll_received_blocks": len(new_blocks),
                "total_blocks": len(blocks),
                "total_records": len(records),
                "command_responses": command_responses
            },
            "blocks": blocks,
            "records": records
        }

        temp_file = history_file.with_suffix(".tmp")

        temp_file.write_text(
            json.dumps(result, indent=2)
        )

        temp_file.replace(history_file)

        return result

    # =======================================
    # Mini history collection
    # =======================================

    async def collect_history(
        self,
        requested_blocks,
        timeout=None,
        history_file=None
    ):
        """
        Collect a requested number of Mini history blocks.

        BLE transfer is handled by WaveGeneric.
        Mini decoding and persistence are handled here.
        """

        transfer = await super().collect_history(
            requested_blocks=requested_blocks,
            timeout=timeout
        )

        blocks = [
            self.decode_history_block(packet)
            for packet in transfer["packets"]
        ]

        blocks.sort(
            key=lambda block: block["block_timestamp"]
        )

        # Generic collector returns raw command-response bytes.
        command_responses = [
            response.hex(" ")
            for response in transfer["command_responses"]
        ]

        result = self.merge_and_save_history(
            new_blocks=blocks,
            requested_packets=requested_blocks,
            command_responses=command_responses,
            history_file=history_file
        )

        print("========== MINI HISTORY SUMMARY ==========")

        print(
            f"Blocks received this poll: "
            f"{transfer['received_blocks']}/{requested_blocks}"
        )

        print(
            f"Total unique blocks stored: "
            f"{result['retrieval']['total_blocks']}"
        )

        print(
            f"Total unique readings stored: "
            f"{result['retrieval']['total_records']}"
        )

        print(
            f"Complete: {transfer['complete']}"
        )

        print(
            f"Saved: {history_file or self.HISTORY_FILE}"
        )

        return result

    # =======================================
    # ACP collection
    # =======================================

    async def collect_acp(
        self,
        output_file=None,
        response_timeout=None
    ):
        """
        Send the Mini ACP command and save raw notification responses.

        Candidate field interpretations are retained for investigation.
        Raw bytes remain authoritative.
        """

        output_file = Path(
            output_file or self.ACP_FILE
        )

        if response_timeout is None:
            response_timeout = self.ACP_RESPONSE_TIMEOUT

        connected_here = (
            self.client is None or not self.client.is_connected
        )

        if connected_here:
            await self.connect()

        responses = []
        response_event = asyncio.Event()

        request_time = self.timestamp()

        def notification_handler(sender, data):

            raw = bytes(data)
            received = self.timestamp()

            record = {
                "request_timestamp": request_time,
                "response_timestamp": received,
                "device": self.MacAddr,
                "serial": self.SN,
                "command": self.ACP_COMMAND.hex(" "),
                "length": len(raw),
                "raw_hex": raw.hex(" "),
                "raw_bytes": list(raw),

                # Unconfirmed Mini field candidates.
                "illuminance_raw": (
                    raw[7] if len(raw) >= 8 else None
                ),

                "illuminance_lux": (
                    int.from_bytes(raw[22:24], "little")
                    if len(raw) >= 24 else None
                ),

                "battery__mv": (
                    int.from_bytes(raw[26:28], "little")
                    if len(raw) >= 28 else None
                )
            }

            responses.append(record)
            response_event.set()

            print("\nACP response received:")
            print("Length:", len(raw))
            print("Hex:", raw.hex(" "))

        notify_started = False

        try:

            client = self.client

            characteristic = client.services.get_characteristic(
                self.HISTORY_COMMAND_UUID
            )

            if characteristic is None:
                raise RuntimeError(
                    "Mini ACP characteristic not found"
                )

            await client.start_notify(
                self.HISTORY_COMMAND_UUID,
                notification_handler
            )

            notify_started = True

            await asyncio.sleep(1)

            print(
                "Sending ACP command:",
                self.ACP_COMMAND.hex(" ")
            )

            await client.write_gatt_char(
                self.HISTORY_COMMAND_UUID,
                self.ACP_COMMAND,
                response=True
            )

            try:

                await asyncio.wait_for(
                    response_event.wait(),
                    timeout=response_timeout
                )

                # Allow additional notifications to arrive.
                await asyncio.sleep(1)

            except asyncio.TimeoutError:
                print("WARNING: No ACP response received.")

        finally:

            if (
                notify_started
                and self.client is not None
                and self.client.is_connected
            ):
                await self.client.stop_notify(
                    self.HISTORY_COMMAND_UUID
                )

            if connected_here:
                await self.disconnect()

        if not responses:
            print("No ACP responses to save.")
            return []

        output_file.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        with output_file.open("a") as file:
            for record in responses:
                file.write(
                    json.dumps(record) + "\n"
                )

        print("========== ACP SUMMARY ==========")
        print(f"Responses: {len(responses)}")
        print(f"Saved to: {output_file}")

        return responses
