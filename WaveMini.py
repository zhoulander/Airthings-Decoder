
#!/usr/bin/env python3
"""Airthings Wave Mini device implementation."""

import struct
from datetime import datetime, timezone

from WaveGeneric import WaveGeneric
from HistoryStore import HistoryStore

class WaveMini(WaveGeneric):

    # =======================================
    # Device characteristics
    # =======================================

    SERVICE_UUID = "b42e3882-ade7-11e4-89d3-123b93f75cba"
    ACP_CHARACTERISTIC_UUID = "b42e3ef4-ade7-11e4-89d3-123b93f75cba"
    HISTORY_DATA_CHARACTERISTIC_UUID = "b42e41c4-ade7-11e4-89d3-123b93f75cba"

    HISTORY_PACKET_LENGTH = 205
    MAX_HISTORY_RECORDS = 12

    # =======================================
    # History protocol
    # =======================================

    MODE = 2
    HOURS = 0 #Place holder unknown function in Mini

    ROUTINE_PACKETS = 3
    FULL_PACKETS = 8192

    PACKET_DURATION_MINUTES = 60
    RECORDS_PER_PACKET = 12

    RECORD_OFFSET = 25
    RECORD_SIZE = 15
    MAX_RECORDS = 12


    # =======================================
    # Sensor definitions
    # =======================================

    class Sensors(WaveGeneric.Sensors):
        CHARACTERISTIC_UUID = "b42e3b98-ade7-11e4-89d3-123b93f75cba"

        NUMBER_OF_SENSORS = 3

        SENSOR_IDX_TEMPERATURE = 0
        SENSOR_IDX_HUMIDITY = 1
        SENSOR_IDX_VOC_LVL = 2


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
            self.characteristic_uuid = self.CHARACTERISTIC_UUID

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
    # ACP Decoder
    # =======================================

    def decode_acp_response(self, raw):
        """
        Decode confirmed Wave Mini ACP response fields.
        """

        # Validate command and minimum response length.
        if len(raw) < 28:
            return {
                "valid": False,
                "error": "ACP response too short"
            }

        if raw[0] != self.ACP_COMMAND[0]:
            return {
                "valid": False,
                "error": "Unexpected ACP response command"
            }

        return {
            "valid": True,
            "illuminance_raw": raw[7],
            "illuminance_lux": int.from_bytes(
                raw[22:24], "little"
            ),
            "battery_mv": int.from_bytes(
                raw[26:28], "little"
            )
        }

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

            temp_raw, pressure_raw, rh_raw, voc, u2 = struct.unpack_from(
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
                "pressure_hpa": pressure_raw / 50.0,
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
    # Mini history collection
    # =======================================

    async def collect_history(
        self,
        hours,
        timeout=None,
        history_file=None
    ):
        """
        Collect a requested number of hours of Mini history.

        Converts hours into packets, delegates BLE transfer
        to WaveGeneric, decodes the packets, and saves history.
        """

        requested_packets = self.calculate_history_packets(hours)

        transfer = await super().collect_history(
            requested_blocks=requested_packets,
            timeout=timeout
        )

        blocks = [
            self.decode_history_block(packet)
            for packet in transfer["packets"]
        ]

        blocks.sort(
            key=lambda block: block["block_timestamp"]
        )

        command_responses = [
            response.hex(" ")
            for response in transfer["command_responses"]
        ]

        retrieval = {
            "mode": self.MODE,
            "requested_hours": hours,
            "protocol_hours_field": self.HOURS,
            "requested_blocks_per_poll": requested_packets,
            "last_poll_received_blocks": len(blocks),
            "command_responses": command_responses
        }

        result = self.save_history(
            new_blocks=blocks,
            retrieval=retrieval,
            storage_dir=self.HISTORY_DIR
        )

        print("========== MINI HISTORY SUMMARY ==========")

        print(
            f"Requested history: {hours} hours "
            f"({requested_packets} packets)"
        )

        print(
            f"Blocks received this poll: "
            f"{transfer['received_blocks']}/{requested_packets}"
        )

        print(
            f"Total unique blocks stored: "
            f"{result['retrieval']['total_blocks']}"
        )

        print(
            f"Total unique readings stored: "
            f"{result['retrieval']['total_records']}"
        )

        print(f"Complete: {transfer['complete']}")
        print(f"Saved: {self.HISTORY_DIR / f'{self.model_id}_{self.actual_serial or self.SN}.json'}")
        return result
