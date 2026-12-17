
#!/usr/bin/env python3
"""Airthings Wave Mini device implementation."""

import asyncio
import struct
from datetime import datetime, timezone

from WaveGeneric import WaveGeneric


class WaveMini(WaveGeneric):

    # Device characteristics
    MODEL_NAME = "Wave Mini"
    MODEL_ID = 2920

    SERVICE_UUID = "b42e3882-ade7-11e4-89d3-123b93f75cba"
    ACP_CHARACTERISTIC_UUID = "b42e3ef4-ade7-11e4-89d3-123b93f75cba"
    HISTORY_DATA_CHARACTERISTIC_UUID = "b42e41c4-ade7-11e4-89d3-123b93f75cba"

    # History protocol
    MODE = 2
    HOURS = 168  # Protocol field; purpose not fully understood for Mini.

    ROUTINE_PACKETS = 3
    FULL_PACKETS = 5000

    HISTORY_PACKET_LENGTH = 205
    MAX_HISTORY_RECORDS = 12
    RECORDS_PER_PACKET = 12
    PACKET_DURATION_MINUTES = 60
    SAMPLE_INTERVAL_SECONDS = 300
    RECORD_OFFSET = 25
    RECORD_SIZE = 15

    # Configuration commands
    CONFIG_READ_COMMAND = bytes.fromhex("66 00")
    CONFIG_WRITE_COMMAND = bytes.fromhex("66 01")
    CONFIG_RESPONSE_TIMEOUT = 5

    class Sensors(WaveGeneric.Sensors):
        CHARACTERISTIC_UUID = "b42e3b98-ade7-11e4-89d3-123b93f75cba"
        DATA_FORMAT = "<HHHHHHLL"

        def decode(self, raw_data):
            (
                unused01,
                temperature,
                pressure,
                humidity,
                voc,
                unused02,
                unused03,
                unused04,
            ) = struct.unpack(self.DATA_FORMAT, raw_data)

            return {
                "temperature_c": round(temperature / 100 - 273.15, 2),
                "pressure_hpa": pressure / 50.0,
                "humidity_pct": round(humidity / 100, 2),
                "voc_ppb": voc,
            }

    @staticmethod
    def decode_firmware_version(raw):
        if raw == 0xFFFFFFFF:
            return None

        major = (raw >> 24) & 0xFF
        minor = (raw >> 16) & 0xFF
        patch = (raw >> 8) & 0xFF

        if major == minor == patch == 0:
            return None

        return f"{major}.{minor}.{patch}"

    # ACP decoder

    def decode_acp_response(self, raw):
        """Decode Wave Mini ACP response fields."""

        raw = bytes(raw)

        if len(raw) != 34:
            return {
                "valid": False,
                "error": f"Unexpected ACP response length: {len(raw)}",
            }

        if raw[0] != self.ACP_COMMAND[0]:
            return {
                "valid": False,
                "error": "Unexpected ACP response command",
            }

        values = struct.unpack("<2L4B2HL4HL", raw[2:])
        illuminance_lux = int.from_bytes(raw[22:24], "little")
        battery_mv = values[11]

        return {
            "valid": True,
            "airthingschip": {
                "ble": values[1],
                "sub": values[8],
            },
            "illuminance_lux": illuminance_lux,
            "battery_mv": battery_mv,
            "battery_voltage_v": battery_mv / 1000.0,
            "raw_hex": raw.hex(" "),
        }

    # Configuration

    async def collect_config(self, response_timeout=None):
        """
        Read and decode the Wave Mini configuration.

        Sends 66 00 through the ACP characteristic and decodes
        the configuration response.
        """

        from WaveMiniConfig import decode_config, print_config

        if response_timeout is None:
            response_timeout = self.CONFIG_RESPONSE_TIMEOUT

        connected_here = (
            self.client is None or not self.client.is_connected
        )

        if connected_here:
            await self.connect()

        responses = []
        response_event = asyncio.Event()

        def notification_handler(sender, data):
            raw = bytes(data)

            if not raw.startswith(self.CONFIG_READ_COMMAND):
                self._debug("Ignoring unrelated ACP response.")
                return

            self._debug(
                "Configuration response received:",
                raw.hex(" ").upper(),
            )

            responses.append(raw)
            response_event.set()

        notify_started = False

        try:
            client = self.client
            characteristic = client.services.get_characteristic(
                self.ACP_CHARACTERISTIC_UUID
            )

            if characteristic is None:
                raise RuntimeError("ACP characteristic not found")

            await client.start_notify(
                self.ACP_CHARACTERISTIC_UUID,
                notification_handler,
            )
            notify_started = True

            await asyncio.sleep(0.5)

            self._debug(
                "Requesting Wave Mini configuration:",
                self.CONFIG_READ_COMMAND.hex(" "),
            )

            await client.write_gatt_char(
                self.ACP_CHARACTERISTIC_UUID,
                self.CONFIG_READ_COMMAND,
                response=True,
            )

            await asyncio.wait_for(
                response_event.wait(),
                timeout=response_timeout,
            )

        except asyncio.TimeoutError:
            raise TimeoutError(
                "Wave Mini did not return a configuration response."
            )

        finally:
            try:
                if (
                    notify_started
                    and self.client is not None
                    and self.client.is_connected
                ):
                    await self.client.stop_notify(
                        self.ACP_CHARACTERISTIC_UUID
                    )
            finally:
                if connected_here:
                    await self.disconnect()

        config = decode_config(responses[-1])

        print("\n========== WAVE MINI CONFIGURATION ==========")
        print_config(config)
        print("\nConfiguration read successful.", flush=True)

        return config

    async def write_config_and_verify(self, config, response_timeout=None):
        from WaveMiniConfig import (
            encode_config_write,
            decode_config,
            print_config,
        )

        return await self._write_config_and_verify(
            config,
            encode_config_write,
            decode_config,
            print_config,
            "Wave Mini",
            response_timeout,
        )

    # Device clock

    async def _wait_for_acp_response(
        self,
        response_queue,
        expected_prefix,
        timeout=5,
    ):
        """Wait for a matching ACP response, logging unrelated responses."""

        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout

        while True:
            remaining = deadline - loop.time()

            if remaining <= 0:
                raise asyncio.TimeoutError(
                    f"Timed out waiting for ACP response "
                    f"{expected_prefix.hex(' ')}"
                )

            raw = await asyncio.wait_for(
                response_queue.get(),
                timeout=remaining,
            )

            raw = bytes(raw)

            if raw.startswith(expected_prefix):
                return raw

            self._debug(
                "Ignoring unrelated ACP response while waiting for "
                f"{expected_prefix.hex(' ')}: {raw.hex(' ')}"
            )
    def is_valid_device_timestamp(self, timestamp, now=None):
        """Check whether a Mini timestamp is within an acceptable range."""
        if now is None:
            now = int(datetime.now(timezone.utc).timestamp())

        return now - 300 <= timestamp <= now + 300

    async def validate_device_time(self, client, response_queue):
        """Check the Mini clock using the Android-compatible read sequence."""

        async def send_and_wait(command, expected_prefix, timeout=5):
            await client.write_gatt_char(
                self.ACP_CHARACTERISTIC_UUID,
                command,
                response=False,
            )

            return await self._wait_for_acp_response(
                response_queue,
                expected_prefix,
                timeout,
            )

        # Android performs three clock reads, waiting for each response.
        response = None

        for index in range(3):
            response = await send_and_wait(
                bytes.fromhex("6d"),
                bytes.fromhex("6d 00"),
            )

            if len(response) != 34:
                raise RuntimeError(
                    f"Unexpected Mini clock response length: {len(response)}"
                )

            if index < 2:
                await asyncio.sleep(0.3)

        device_timestamp = struct.unpack_from("<I", response, 30)[0]
        now = int(datetime.now(timezone.utc).timestamp())

        if self.is_valid_device_timestamp(device_timestamp, now):
            print(
                "Wave Mini clock is valid: "
                f"{datetime.fromtimestamp(device_timestamp, timezone.utc).isoformat()}",
                flush=True,
            )
            return True

        print(
            f"Wave Mini clock invalid ({device_timestamp}). "
            "Setting device time...",
            flush=True,
        )

        result = await self.send_time(now)

        if not result["success"]:
            raise RuntimeError("Wave Mini did not acknowledge clock setting")

        response = await send_and_wait(
            bytes.fromhex("6d"),
            bytes.fromhex("6d 00"),
        )

        if len(response) != 34:
            raise RuntimeError(
                f"Unexpected Mini clock verification length: {len(response)}"
            )

        verified_timestamp = struct.unpack_from("<I", response, 30)[0]

        if not self.is_valid_device_timestamp(verified_timestamp, now):
            raise RuntimeError(
                "Wave Mini clock verification failed: "
                f"sent {now}, received {verified_timestamp}"
            )

        print("Wave Mini clock successfully synchronized.", flush=True)
        return True

    async def send_time(self, timestamp=None):
        """Set the Wave Mini clock using a Unix timestamp."""

        now = (
            timestamp
            if timestamp is not None
            else int(datetime.now(timezone.utc).timestamp())
        )

        command = struct.pack("<BI", 0x6F, now)

        raw = await self._execute_acp_command(
            command=command,
            response_prefix=bytes([0x6F, 0x00]),
        )

        if len(raw) != 2:
            raise ValueError(
                f"Unexpected Wave Mini Set Time response length: {len(raw)}"
            )

        response_command, confirmation = struct.unpack("<BB", raw)

        if response_command != 0x6F:
            raise ValueError(
                f"Unexpected Set Time response command: 0x{response_command:02X}"
            )

        return {
            "sent_timestamp": now,
            "sent_time_utc": datetime.fromtimestamp(
                now, timezone.utc
            ).isoformat(),
            "confirmation": confirmation,
            "success": confirmation == 0,
            "raw_hex": raw.hex(" "),
        }

    async def prepare_history_request(self, client, response_queue=None):
        """Query the Mini for its latest available history index."""

        if response_queue is None:
            raise RuntimeError("ACP response queue is required.")

        command = bytes.fromhex("03 00")

        await client.write_gatt_char(
            self.ACP_CHARACTERISTIC_UUID,
            command,
            response=False,
        )

        response = await self._wait_for_acp_response(
            response_queue,
            command,
            timeout=10,
        )

        if len(response) < 6:
            raise RuntimeError(
                f"Invalid Mini 03 00 response: {response.hex(' ')}"
            )

        latest_index = int.from_bytes(response[4:6], "little")

        self.latest_history_index = latest_index
        self.available_history_packets = latest_index + 1

        self._debug(
            "Mini history availability:",
            f"latest index={latest_index}",
            f"available packets={latest_index + 1}",
        )
        
    # History request and response

    def report_history_packet(self, packet, received, requested):
        """Report a received Wave Mini history block and its UTC time."""

        packet = bytes(packet)
        block_timestamp = struct.unpack_from("<I", packet, 4)[0]

        block_time_utc = datetime.fromtimestamp(
            block_timestamp,
            timezone.utc,
        ).isoformat()

        print(
            f"Received block {packet[0]:02x} "
            f"({packet[3]} records, {block_time_utc}) "
            f"[{received}/{requested}]",
            flush=True,
        )

    def get_history_request_count(self, requested_blocks):
        """Limit the request to the available Mini history packets."""

        if self.available_history_packets is None:
            raise RuntimeError(
                "Mini history availability has not been queried."
            )

        return min(requested_blocks, self.available_history_packets)

    def build_history_request(self, requested_blocks):
        """Request the specified number of Mini history packets."""

        if self.latest_history_index is None:
            raise RuntimeError(
                "Latest history index has not been initialized."
            )

        return struct.pack(
            "<BHH",
            0x01,
            self.MODE,
            requested_blocks - 1,
        )

    def handle_history_command(self, data):
        """Decode the Wave Mini history command response."""

        data = bytes(data)

        if len(data) < 4:
            return {
                "status": "unknown",
                "raw": data.hex(" "),
            }

        command = data[0]
        status = data[1]
        reported_packets = int.from_bytes(data[-2:], "big")

        if command == 0x01 and status == 0x00:
            return {
                "status": "success",
                "reported_packets": reported_packets,
                "raw": data.hex(" "),
            }

        if command == 0x01:
            return {
                "status": "error",
                "status_code": status,
                "reported_packets": reported_packets,
                "raw": data.hex(" "),
            }

        return {
            "status": "unknown",
            "raw": data.hex(" "),
        }

    def is_history_complete_response(self, data, requested_blocks):
        """
        Wave Mini reports how many history blocks are available.

        The reported count may be smaller than the requested count.
        """

        data = bytes(data)

        if len(data) < 4:
            return False

        if data[0] != 0x01 or data[1] != 0x00:
            return False

        response_count = int.from_bytes(data[-2:], "big")
        return 0 <= response_count <= requested_blocks

    # History packet validation

    def get_history_packet_identity(self, packet):
        """Identify a history block by ID and timestamp."""

        packet = bytes(packet)

        if len(packet) < 8:
            return packet

        block_id = packet[0]
        block_timestamp = struct.unpack_from("<I", packet, 4)[0]

        return block_id, block_timestamp

    def is_valid_history_packet(self, packet):
        """Validate a Wave Mini history packet, including its timestamp."""

        if len(packet) != self.HISTORY_PACKET_LENGTH:
            return False

        if packet[3] > self.MAX_HISTORY_RECORDS:
            return False

        block_timestamp = struct.unpack_from("<I", packet, 4)[0]

        latest_plausible_timestamp = int(
            datetime.now(timezone.utc).timestamp()
        ) + 24 * 60 * 60

        # Reject uninitialized and impossible future timestamps.
        return 0 < block_timestamp <= latest_plausible_timestamp

    # History decoder

    @classmethod
    def decode_history_block(cls, data):
        """Decode one 205-byte Wave Mini history packet."""

        data = bytes(data)

        if len(data) != cls.HISTORY_PACKET_LENGTH:
            raise ValueError(f"Unexpected packet length: {len(data)}")

        block_id = data[0]
        count = min(data[3], cls.RECORDS_PER_PACKET)
        block_ts = struct.unpack_from("<I", data, 4)[0]

        block_time = datetime.fromtimestamp(
            block_ts,
            timezone.utc,
        ).isoformat()

        records = []

        for index in range(count):
            timestamp = block_ts + index * cls.SAMPLE_INTERVAL_SECONDS

            sample_time = datetime.fromtimestamp(
                timestamp,
                timezone.utc,
            ).isoformat()

            pos = cls.RECORD_OFFSET + index * cls.RECORD_SIZE
            flag = data[pos]

            temp_raw, pressure_raw, rh_raw, voc, u2 = struct.unpack_from(
                "<HHHHH",
                data,
                pos + 1,
            )

            counter = struct.unpack_from("<I", data, pos + 11)[0]
            raw = data[pos:pos + cls.RECORD_SIZE].hex(" ")

            records.append({
                "id": raw.replace(" ", ""),
                "block_id": block_id,
                "block_timestamp": block_ts,
                "block_time_utc": block_time,
                "timestamp": timestamp,
                "timestamp_utc": sample_time,
                "index": index,
                "sample": index + 1,
                "temperature_c": round(temp_raw / 100 - 273.15, 2),
                "humidity_pct": round(rh_raw / 100, 2),
                "voc_ppb": voc,
                "flag": flag,
                "pressure_hpa": pressure_raw / 50.0,
                "unknown2": u2,
                "counter": counter,
                "raw_hex": raw,
            })

        return {
            "block_id": block_id,
            "block_id_hex": f"0x{block_id:02x}",
            "block_timestamp": block_ts,
            "block_time_utc": block_time,
            "record_count": count,
            "header_status": data[24],
            "raw_hex": data.hex(" "),
            "records": records,
        }

    # History synchronization

    async def _get_history_sync_state(self):
        """Get the latest Wave Mini history position from the device."""

        transfer = await super().collect_history(
            requested_blocks=1,
        )

        packets = [
            packet
            for packet in transfer["packets"]
            if self.is_valid_history_packet(packet)
        ]

        if not packets:
            raise RuntimeError(
                "Wave Mini did not return a valid history packet "
                "while checking sync state."
            )

        latest_packet = max(
            packets,
            key=lambda packet: struct.unpack_from("<I", packet, 4)[0],
        )

        block_id, latest_timestamp = self.get_history_packet_identity(
            latest_packet
        )

        return {
            "series_id": "wave-mini",
            "latest_index": latest_timestamp,
            "available_blocks": self.FULL_PACKETS,
        }

    def _parse_history_checkpoint(self, block_id):
        """Parse a Wave Mini checkpoint: timestamp:block_id."""

        try:
            timestamp, packet_id = map(int, block_id.split(":"))
        except (AttributeError, TypeError, ValueError):
            raise ValueError(
                "Wave Mini block ID must be 'timestamp:block_id'"
            )

        if timestamp <= 0 or not 0 <= packet_id <= 255:
            raise ValueError("Invalid Wave Mini block ID")

        return "wave-mini", timestamp

    def _count_history_blocks_since(
        self,
        checkpoint_index,
        latest_index,
    ):
        """Estimate elapsed hourly packets, including safety overlap."""

        elapsed_seconds = max(0, latest_index - checkpoint_index)
        elapsed_hours = (elapsed_seconds + 3599) // 3600

        # One checkpoint overlap plus one extra safety block.
        return max(2, elapsed_hours + 2)

    async def _collect_history_blocks(
        self,
        requested_blocks,
        timeout=None,
    ):
        """Wave Mini requests one packet per hour."""

        return await self.collect_history(
            hours=requested_blocks,
            timeout=timeout,
        )

    def format_history_checkpoint(self, block):
        """Format a stored Mini block as timestamp:block_id."""

        if block is None:
            return None

        return (
            f"{block['block_timestamp']}:"
            f"{block['block_id']}"
        )

    # History collection

    async def collect_history(
        self,
        hours=1,
        full=False,
        timeout=None,
        response=False,
    ):
        """Collect and store Wave Mini history."""

        if full:
            requested_packets = self.FULL_PACKETS
            hours = requested_packets
        else:
            if hours is None:
                raise ValueError("Specify hours or use full=True")

            requested_packets = self.calculate_history_packets(hours)

        transfer = await super().collect_history(
            requested_blocks=requested_packets,
            timeout=timeout,
            response=response,
        )

        blocks = [
            self.decode_history_block(packet)
            for packet in transfer["packets"]
        ]

        blocks.sort(key=lambda block: block["block_timestamp"])

        command_responses = [
            response.hex(" ")
            for response in transfer["command_responses"]
        ]

        retrieval = {
            "mode": self.MODE,
            "requested_hours": hours,
            "protocol_hours_field": self.HOURS,
            "requested_blocks_per_poll": transfer["requested_blocks"],
            "last_poll_received_blocks": len(blocks),
            "command_responses": command_responses,
        }

        result = self.save_history(
            new_blocks=blocks,
            retrieval=retrieval,
            storage_dir=self.HISTORY_DIR,
        )

        # Keep this summary visible: the dashboard/collector relies on
        # clear completion and storage information.
        retrieval = result["retrieval"]

        print("\n========== MINI HISTORY SUMMARY ==========")
        actual_requested = transfer["requested_blocks"]

        print(f"Requested: {actual_requested} packets")
        print(f"Available: {self.available_history_packets} packets")

        print(
            f"Received: {transfer['received_blocks']}/{actual_requested} blocks"
        )
        print(f"Added: {retrieval.get('blocks_added', 0)} blocks, "
              f"{retrieval.get('records_added', 0)} readings")
        print(f"Unchanged: {retrieval.get('records_unchanged', 0)} readings")
        print(f"Updated: {retrieval.get('records_updated', 0)} readings")
        print(f"Rejected: {retrieval.get('blocks_rejected_invalid_timestamp', 0)} blocks")
        print(f"Stored: {retrieval['total_blocks']} blocks, "
              f"{retrieval['total_records']} readings")
        print(f"Complete: {transfer['complete']}")

        store = self._history_store()
        saved_to = (
            "SQLite database"
            if store.backend == "sqlite"
            else self.HISTORY_DIR / f"{self.model_id}_{self.actual_serial or self.SN}.json"
        )
        print(f"Saved: {saved_to}")

        return result
