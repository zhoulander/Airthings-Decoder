
#!/usr/bin/env python3

import csv
import re
import sys
from pathlib import Path

# Airthings ACP commands we've observed
COMMANDS = {
    0x01: "History request",
    0x02: "Unknown command",
    0x66: "Query 1 / settings",
    0x67: "Flash light",
    0x6D: "Query 2 / device status",
    0x71: "Metadata / time",
    0x72: "Unknown",
    0x74: "Unknown",
}

WRITE_OPCODES = {"0x12", "0x52"}
RESPONSE_OPCODES = {"0x1b", "0x1d"}


def parse_hex(value):
    if not value:
        return b""

    pairs = re.findall(r"(?<![0-9a-fA-F])[0-9a-fA-F]{2}(?![0-9a-fA-F])", value)
    return bytes(int(x, 16) for x in pairs)


def describe(data):
    if not data:
        return "EMPTY"

    command = data[0]
    name = COMMANDS.get(command, "Unknown")

    result = [f"{name} (0x{command:02x})"]

    if len(data) >= 2:
        result.append(f"status/byte2=0x{data[1]:02x}")

    # Common six-byte ACP acknowledgement
    if len(data) == 6 and data[1] == 0:
        value = int.from_bytes(data[2:6], "little")
        result.append(f"value={value}")

    # Wave+ Query 2 response
    if len(data) == 30 and data[:2] == b"\x6d\x00":
        elapsed = int.from_bytes(data[2:6], "little")
        illuminance = data[6]
        battery = int.from_bytes(data[26:28], "little")

        result.append(f"elapsed={elapsed}s")
        result.append(f"illuminance_byte={illuminance}")
        result.append(f"battery={battery}mV")

    # Wave+ metadata response
    if len(data) == 15 and data[:2] == b"\x71\x00":
        series_start = int.from_bytes(data[3:7], "little")
        num_records = int.from_bytes(data[11:13], "little")

        result.append(f"series_start={series_start}")
        result.append(f"records={num_records}")

    # Mini settings response observed previously
    if len(data) == 12 and data[:1] == b"\x03":
        result.append("Possible Query 1/settings response")

    return " | ".join(result)


def process_file(filename):
    print("\n" + "=" * 90)
    print(f"FILE: {filename}")
    print("=" * 90)

    with open(filename, newline="", errors="replace") as f:
        reader = csv.DictReader(f, delimiter="\t")

        for row in reader:
            opcode = row.get("btatt.opcode", "").lower()
            handle = row.get("btatt.handle", "")
            value = parse_hex(row.get("btatt.value", ""))

            if not value:
                continue

            # Show every ATT packet that has a handle or payload.
            if not handle and not value:
                continue

            DIRECTIONS = {
                "0x02": "EXCHANGE_MTU",
                "0x03": "MTU_RESPONSE",
                "0x0a": "READ_REQUEST",
                "0x0b": "READ_RESPONSE",
                "0x12": "WRITE_REQUEST",
                "0x13": "WRITE_RESPONSE",
                "0x16": "PREPARE_WRITE",
                "0x18": "EXECUTE_WRITE",
                "0x1b": "NOTIFICATION",
                "0x1d": "INDICATION",
                "0x1e": "CONFIRMATION",
                "0x52": "WRITE_COMMAND",
            }

            direction = DIRECTIONS.get(opcode, f"ATT_{opcode}")

            frame = row.get("frame.number", "")
            timestamp = row.get("frame.time_relative", "")
            source = row.get("_ws.col.Source", "")
            destination = row.get("_ws.col.Destination", "")

            print(
                f"\n#{frame:>5} {timestamp:>12}s "
                f"{direction} handle={handle}"
            )
            print(f"  {source} -> {destination}")
            print(f"  HEX: {value.hex(' ')}")
            print(f"  DEC: {list(value)}")
            print(f"  INFO: {describe(value)}")


def main():
    files = [Path(x) for x in sys.argv[1:]]

    if not files:
        files = [
#            Path.home() / "./Documents/Python/Airthings Decoder/airthings_extracted/btsnoop_hci.log.last.txt",
#            Path.home() / "./Documents/Python/Airthings Decoder/airthings_extracted/btsnoop_hci.log.txt",
            Path.home() / "./Downloads/logs/airthings_extracted/airthings_combined.txt",
        ]

    for filename in files:
        if filename.exists():
            process_file(filename)
        else:
            print(f"Missing: {filename}")


if __name__ == "__main__":
    main()
