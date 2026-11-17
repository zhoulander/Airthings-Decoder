
"""
Generic Airthings Wave device class.

BLE transport uses Bleak.
Device-specific sensor decoding and history request formats
are implemented by individual model classes.
"""

import asyncio
import struct
import math
import json
from datetime import datetime, timezone
from pathlib import Path
from bleak import BleakClient, BleakScanner
from HistoryStore import HistoryStore

class WaveGeneric:

    # =======================================
    # Storage
    # =======================================
    PROJECT_DIR = Path(__file__).resolve().parent
    HISTORY_DIR = PROJECT_DIR / "history"


    SERIAL_UUID = "00002a25-0000-1000-8000-00805f9b34fb"
    MODEL_CHARACTERISTICS = {
        "b42e3b98-ade7-11e4-89d3-123b93f75cba": {
            "model_id": 2920,
            "model": "Airthings Wave Mini",
        },
        "b42e2a68-ade7-11e4-89d3-123b93f75cba": {
            "model_id": 2930,
            "model": "Airthings Wave+",
        },
    }

    DISCOVERY_TIMEOUT = 3.0
    CONNECTION_TIMEOUT = 20.0

    # Model classes configure their history characteristics.
    ACP_CHARACTERISTIC_UUID = None
    HISTORY_DATA_CHARACTERISTIC_UUID = None

    # Access Control Point configuration.
    ACP_COMMAND = bytes([0x6D])
    ACP_RESPONSE_TIMEOUT = 15

    # History packet characteristics.
    PACKET_DURATION_MINUTES = None
    RECORDS_PER_PACKET = None


    class Sensors:

        NUMBER_OF_SENSORS = 1

        def __init__(self):
            self.sensor_version = None
            self.sensor_data = [None] * self.NUMBER_OF_SENSORS
            self.sensor_units = [None] * self.NUMBER_OF_SENSORS
            self.sensor_names = [None] * self.NUMBER_OF_SENSORS
            self.sensor_classes = [None] * self.NUMBER_OF_SENSORS
            self.sensor_format = None
            self.characteristic_uuid = None
            self.actual_serial = None
            self.model_id = None
            self.model_name = None

        def getValue(self, sensor_index):
            return self.sensor_data[sensor_index]

        def getUnit(self, sensor_index):
            return self.sensor_units[sensor_index]

        def conv2radon(self, radon_raw):
            if 0 <= radon_raw <= 16383:
                return radon_raw
            return "N/A"

        def set(self, raw_data):
            raise NotImplementedError(
                "Sensor decoding must be implemented by the device class."
            )

    def __init__(self, SerialNumber, MAC=None):
        self.SN = str(SerialNumber).strip()
        self.MacAddr = MAC

        self.sensors = self.Sensors()

        self.client = None
        self.periph = None
        self.curr_val_char = None

    # =======================================
    # General helpers
    # =======================================

    @staticmethod
    def timestamp():
        return datetime.now(timezone.utc).isoformat()
    
    # =======================================
    # Serial number utilities
    # =======================================

    @staticmethod
    def _normalize_serial(serial):
        serial = str(serial).strip()

        if serial.isdigit():
            return str(int(serial))

        return serial

    @classmethod
    def _serials_match(cls, first, second):
        return (
            cls._normalize_serial(first)
            == cls._normalize_serial(second)
        )

    @staticmethod
    def parseSerialNumber(manufacturer_data):
        """Decode an Airthings serial number from manufacturer bytes."""

        if manufacturer_data is None:
            return "Unknown"

        try:
            if isinstance(manufacturer_data, str):
                data = bytes.fromhex(manufacturer_data)
            else:
                data = bytes(manufacturer_data)

            # Handle payloads that include the company identifier.
            if len(data) >= 6 and data[:2] == b"\x34\x03":
                data = data[2:]

            if len(data) < 4:
                return "Unknown"

            return int.from_bytes(data[:4], "little")

        except (TypeError, ValueError):
            return "Unknown"

    @classmethod
    async def identify_device(cls, address):
        """Connect to a BLE address and identify its Airthings device."""

        client = BleakClient(
            address,
            timeout=cls.CONNECTION_TIMEOUT
        )

        try:
            await client.connect()

            if not client.is_connected:
                raise RuntimeError("Connection failed")

            # Read the actual serial number from GATT.
            serial_char = client.services.get_characteristic(
                cls.SERIAL_UUID
            )

            if serial_char is None:
                raise RuntimeError(
                    "Device has no serial-number characteristic"
                )

            raw_serial = await client.read_gatt_char(serial_char)

            actual_serial = (
                raw_serial.decode("ascii")
                .strip("\x00")
                .strip()
            )

            if not actual_serial:
                raise RuntimeError("Device returned an empty serial")

            # Identify model from its sensor characteristic.
            model_info = None

            for uuid, info in cls.MODEL_CHARACTERISTICS.items():
                if client.services.get_characteristic(uuid) is not None:
                    model_info = info
                    break

            if model_info is None:
                raise RuntimeError(
                    "Unrecognized Airthings model characteristics"
                )

            return {
                "address": address,
                "serial": actual_serial,
                "model_id": model_info["model_id"],
                "model": model_info["model"],
            }

        finally:
            if client.is_connected:
                await client.disconnect()

    # =======================================
    # BLE discovery
    # =======================================

    async def discover(self):
        """Find a device by verifying its GATT serial number."""

        print(f"Scanning for device {self.SN}...")

        discovered = await BleakScanner.discover(
            timeout=self.DISCOVERY_TIMEOUT,
            return_adv=True
        )

        for address, (device, advertisement) in discovered.items():

            if 0x0334 not in advertisement.manufacturer_data:
                continue

            try:
                identity = await self.identify_device(address)

            except Exception as exc:
                print(
                    f"Could not identify device at {address}: {exc}"
                )
                continue

            print(
                f"Found candidate: {identity['model']} "
                f"serial {identity['serial']}"
            )

            if self._serials_match(
                identity["serial"],
                self.SN
            ):
                self.MacAddr = address
                self.actual_serial = identity["serial"]
                self.model_id = identity["model_id"]
                self.model_name = identity["model"]

                print(
                    f"Found {self.model_name} "
                    f"serial {self.actual_serial} at {address}"
                )

                return address

        raise RuntimeError(
            f"Could not find Airthings device with serial {self.SN}"
        )

    # =======================================
    # Connection management
    # =======================================

    async def connect(self):

        if self.client is not None and self.client.is_connected:
            return

        if self.MacAddr is None:
            await self.discover()

        client = BleakClient(
            self.MacAddr,
            timeout=self.CONNECTION_TIMEOUT
        )

        try:
            await client.connect()

            if not client.is_connected:
                raise RuntimeError(
                    f"Could not connect to {self.MacAddr}"
                )

            # Services are available after a successful connection.
            serial_char = client.services.get_characteristic(
                self.SERIAL_UUID
            )

            if serial_char is None:
                raise RuntimeError(
                    "Device has no serial-number characteristic"
                )

            actual_serial = (
                await client.read_gatt_char(serial_char)
            ).decode("ascii").strip("\x00").strip()

            if not actual_serial:
                raise RuntimeError("Device returned an empty serial")

            if not self._serials_match(actual_serial, self.SN):
                raise RuntimeError(
                    f"Serial mismatch: expected {self.SN}, "
                    f"device reports {actual_serial}"
                )

            self.actual_serial = actual_serial

            # Identify the connected model.
            model_info = None

            for uuid, info in self.MODEL_CHARACTERISTICS.items():
                if client.services.get_characteristic(uuid) is not None:
                    model_info = info
                    break

            if model_info is None:
                raise RuntimeError(
                    "Unrecognized Airthings model"
                )

            self.model_id = model_info["model_id"]
            self.model_name = model_info["model"]

            sensor_char = client.services.get_characteristic(
                self.sensors.characteristic_uuid
            )

            if sensor_char is None:
                raise RuntimeError(
                    f"Sensor characteristic "
                    f"{self.sensors.characteristic_uuid} not found"
                )

            self.client = client
            self.periph = client
            self.curr_val_char = sensor_char

            print(f"Connected to Airthings device {self.SN}")

        except Exception:
            if client.is_connected:
                await client.disconnect()
            raise

    async def read(self):

        if self.client is None or not self.client.is_connected:
            raise RuntimeError("Device is not connected.")

        if self.curr_val_char is None:
            raise RuntimeError("Sensor characteristic is unavailable.")

        raw_data = await self.client.read_gatt_char(
            self.curr_val_char
        )

        try:
            unpacked = struct.unpack(
                self.sensors.sensor_format,
                raw_data
            )
        except struct.error as exc:
            raise ValueError(
                f"Unexpected sensor data length: {len(raw_data)} bytes"
            ) from exc

        return self.sensors.set(unpacked)

    async def disconnect(self):

        if self.client is not None:
            if self.client.is_connected:
                await self.client.disconnect()

        self.client = None
        self.periph = None
        self.curr_val_char = None

    # =======================================
    # Generic history storage
    # =======================================
 
    @property
    def acp_file(self):
        serial = self.actual_serial or self.SN

        return (
            self.HISTORY_DIR
            / f"{self.model_id}_{serial}_acp.json"
        )


    def save_history(
        self,
        new_blocks,
        retrieval,
        storage_dir="history"
    ):
        """Save decoded history using HistoryStore."""

        if self.model_id is None:
            raise RuntimeError(
                "Device model is unknown. Connect before saving history."
            )

        store = HistoryStore(
            model_id=self.model_id,
            serial=self.actual_serial or self.SN,
            storage_dir=storage_dir
        )

        device = {
            "name": self.model_name,
            "model_id": self.model_id,
            "serial": self.actual_serial or self.SN,
            "address": self.MacAddr
        }
        print(f"HistoryStore output path: {store.history_file.resolve()}")
        return store.merge_and_save_history(
            new_blocks=new_blocks,
            device=device,
            retrieval=retrieval
        )



    # =======================================
    # Generic history collection
    # =======================================

    def calculate_history_packets(self, hours):
        """Convert requested history duration into packet count."""

        if self.PACKET_DURATION_MINUTES is None:
            raise NotImplementedError(
                "Packet duration is not configured for this device."
            )

        if hours <= 0:
            raise ValueError("hours must be greater than zero")

        packet_duration_hours = (
            self.PACKET_DURATION_MINUTES / 60
        )

        return math.ceil(hours / packet_duration_hours)

    def get_history_packet_identity(self, packet):
        """Return the identity used to deduplicate a history packet."""
        return bytes(packet)

    def is_valid_history_packet(self, packet):
        """
        Validate a raw history packet.

        Base implementation accepts all packets.
        Device-specific classes can override this.
        """
        return True

    def build_history_request(self, requested_blocks):
        """
        Model-specific history request builder.

        Subclasses must implement this method and return the
        raw command payload for the requested number of blocks.
        """
        raise NotImplementedError(
            "This device does not implement a history request."
        )

    def is_history_complete_response(self, data, requested_blocks):
        """
        Model-specific hook.

        Returns True when a command notification indicates that
        the requested history transfer is complete.
        """
        return False

    async def collect_history(
        self,
        requested_blocks,
        timeout=None
    ):
        """
        Collect a requested number of history blocks.

        Returns raw packets and command responses.
        Does not decode or save history.

        Partial results are returned if the collection times out.
        """

        if not isinstance(requested_blocks, int):
            raise TypeError("requested_blocks must be an integer")

        if not 1 <= requested_blocks <= 65536:
            raise ValueError(
                "requested_blocks must be between 1 and 65536"
            )

        if not self.ACP_CHARACTERISTIC_UUID or not self.HISTORY_DATA_CHARACTERISTIC_UUID:
            raise NotImplementedError(
                "History characteristic UUIDs are not configured."
            )

        # Let the device model construct its own protocol request.
        request = self.build_history_request(requested_blocks)

        if not isinstance(request, bytes):
            raise TypeError(
                "build_history_request() must return bytes"
            )

        connected_here = (
            self.client is None or not self.client.is_connected
        )

        if connected_here:
            await self.connect()

        packets = []
        seen_packets = set()
        command_responses = []

        history_complete = asyncio.Event()
        device_confirmed = False
        timed_out = False

        def command_handler(sender, data):
            nonlocal device_confirmed

            raw = bytes(data)
            command_responses.append(raw)

            print(
                f"History command response: {raw.hex(' ')}",
                flush=True
            )

            if self.is_history_complete_response(raw, requested_blocks):
                device_confirmed = True

                print(
                    "Device signalled history completion.",
                    flush=True
                )

                history_complete.set()

        def history_handler(sender, data):
            raw = bytes(data)

            if not self.is_valid_history_packet(raw):
                print(
                    f"Ignoring invalid history packet "
                    f"({len(raw)} bytes)",
                    flush=True
                )
                return

            identity = self.get_history_packet_identity(raw)

            if identity in seen_packets:
                return

            seen_packets.add(identity)
            packets.append(raw)

            print(
                f"Received history block "
                f"[{len(packets)}/{requested_blocks}]",
                flush=True
            )

            if len(packets) >= requested_blocks:
                history_complete.set()

        command_notify_started = False
        history_notify_started = False

        try:
            client = self.client

            if client.services.get_characteristic(
                self.ACP_CHARACTERISTIC_UUID
            ) is None:
                raise RuntimeError(
                    "History command characteristic not found"
                )

            if client.services.get_characteristic(
                self.HISTORY_DATA_CHARACTERISTIC_UUID
            ) is None:
                raise RuntimeError(
                    "History data characteristic not found"
                )

            await client.start_notify(
                self.ACP_CHARACTERISTIC_UUID,
                command_handler
            )
            command_notify_started = True

            await client.start_notify(
                self.HISTORY_DATA_CHARACTERISTIC_UUID,
                history_handler
            )
            history_notify_started = True

            print(
                f"Requesting {requested_blocks} history blocks...",
                flush=True
            )

            await client.write_gatt_char(
                self.ACP_CHARACTERISTIC_UUID,
                request,
                response=True
            )

            if timeout is None:
                timeout = max(
                    60,
                    min(2400, requested_blocks * 0.3)
                )

            try:
                await asyncio.wait_for(
                    history_complete.wait(),
                    timeout=timeout
                )

            except asyncio.TimeoutError:
                timed_out = True

                print(
                    "History collection timed out. "
                    "Returning blocks received so far.",
                    flush=True
                )

            # Allow notifications already in flight to arrive.
            await asyncio.sleep(0.5)

        finally:
            if self.client is not None and self.client.is_connected:

                if history_notify_started:
                    await self.client.stop_notify(
                        self.HISTORY_DATA_CHARACTERISTIC_UUID
                    )

                if command_notify_started:
                    await self.client.stop_notify(
                        self.ACP_CHARACTERISTIC_UUID
                    )

            if connected_here:
                await self.disconnect()

        return {
            "requested_blocks": requested_blocks,
            "received_blocks": len(packets),
            "complete": len(packets) >= requested_blocks,
            "device_confirmed": device_confirmed,
            "timed_out": timed_out,
            "packets": packets,
            "command_responses": command_responses
        }
    
    # =======================================
    # ACP collection
    # =======================================

    def decode_acp_response(self, raw):
        """
        Decode an ACP response.

        Device-specific subclasses can override this method.
        The generic implementation preserves the raw response only.
        """

        return {}

    async def collect_acp(
        self,
        output_file=None,
        response_timeout=None
    ):
        """
        Send the ACP command and save raw notification responses.

        Model-specific response decoding is handled by subclasses.
        Raw bytes remain authoritative.
        """

        if not self.ACP_CHARACTERISTIC_UUID:
            raise NotImplementedError(
                "ACP characteristic is not configured for this device."
            )

        if response_timeout is None:
            response_timeout = self.ACP_RESPONSE_TIMEOUT

        if output_file is None:
            output_file = self.acp_file

        output_file = Path(output_file)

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
                "serial": self.actual_serial or self.SN,
                "command": self.ACP_COMMAND.hex(" "),
                "length": len(raw),
                "raw_hex": raw.hex(" "),
                "raw_bytes": list(raw),
                "decoded": self.decode_acp_response(raw)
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
                self.ACP_CHARACTERISTIC_UUID
            )

            if characteristic is None:
                raise RuntimeError(
                    "ACP characteristic not found"
                )

            await client.start_notify(
                self.ACP_CHARACTERISTIC_UUID,
                notification_handler
            )

            notify_started = True

            await asyncio.sleep(1)

            print(
                "Sending ACP command:",
                self.ACP_COMMAND.hex(" ")
            )

            await client.write_gatt_char(
                self.ACP_CHARACTERISTIC_UUID,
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
                    self.ACP_CHARACTERISTIC_UUID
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
