
#!/usr/bin/env python3
"""
Airthings Wave Mini configuration decoder.

Experimental protocol:
    66 00 = Read configuration
    66 01 = Write configuration

Known fields:
    4-byte unknown prefix (preserved)
    Humidity transitions
    VOC low/high

Unknown:
    Meaning of the first four data bytes
    Temperature thresholds (not decoded)

All multi-byte threshold values are little-endian.
"""

import struct
from dataclasses import dataclass, replace


CONFIG_READ = bytes.fromhex("66 00")
CONFIG_WRITE = bytes.fromhex("66 01")
CONFIG_FORMAT = "<4B2H"
CONFIG_SIZE = struct.calcsize(CONFIG_FORMAT)
CONFIG_HEADER_SIZE = 6


@dataclass
class WaveMiniConfig:
    unknown_prefix: bytes
    humidity_good_to_fair: int
    humidity_fair_to_poor: int
    humidity_fair_to_good: int
    humidity_poor_to_fair: int
    voc_low: int
    voc_high: int
    response_trailer: bytes = b""


def decode_config(raw: bytes) -> WaveMiniConfig:
    """Decode a Wave Mini 66 00 configuration response."""

    expected_size = CONFIG_HEADER_SIZE + CONFIG_SIZE

    if len(raw) < expected_size:
        raise ValueError(
            f"Response too short: {len(raw)} bytes; "
            f"expected at least {expected_size}"
        )

    if raw[:2] != CONFIG_READ:
        raise ValueError(f"Unexpected response: {raw[:2].hex(' ')}")

    values = struct.unpack_from(CONFIG_FORMAT, raw, CONFIG_HEADER_SIZE)

    return WaveMiniConfig(
        unknown_prefix=raw[2:CONFIG_HEADER_SIZE],
        humidity_good_to_fair=values[0],
        humidity_fair_to_poor=values[1],
        humidity_fair_to_good=values[2],
        humidity_poor_to_fair=values[3],
        voc_low=values[4],
        voc_high=values[5],
        response_trailer=raw[expected_size:],
    )


def config_to_dict(config: WaveMiniConfig) -> dict:
    """Convert decoded configuration into dashboard-friendly data."""

    return {
        field: getattr(config, field)
        for field in (
            "humidity_good_to_fair",
            "humidity_fair_to_poor",
            "humidity_fair_to_good",
            "humidity_poor_to_fair",
            "voc_low",
            "voc_high",
        )
    }


def humidity_bands(config: WaveMiniConfig) -> list:
    """Convert humidity transition points into readable bands."""

    p_to_f = config.humidity_poor_to_fair
    f_to_g = config.humidity_fair_to_good
    g_to_f = config.humidity_good_to_fair
    f_to_p = config.humidity_fair_to_poor

    thresholds = (p_to_f, f_to_g, g_to_f, f_to_p)

    if not (0 <= p_to_f <= f_to_g <= g_to_f <= f_to_p <= 100):
        raise ValueError(
            f"Humidity thresholds are not in ascending order: {thresholds}"
        )

    return [
        (0, p_to_f, "Poor"),
        (p_to_f, f_to_g, "Fair"),
        (f_to_g, g_to_f, "Good"),
        (g_to_f, f_to_p, "Fair"),
        (f_to_p, 100, "Poor"),
    ]


def print_config(config: WaveMiniConfig):
    """Print all currently decoded configuration fields."""

    separator = "=" * 48
    divider = "-" * 48

    print(separator)
    print("          AIRTHINGS WAVE MINI CONFIG")
    print(separator)

    print("\nHUMIDITY AIR QUALITY BANDS")
    print(divider)
    for low, high, quality in humidity_bands(config):
        print(f"  {low:3d}% - {high:3d}%  : {quality}")

    print("\nVOC THRESHOLDS")
    print(divider)
    print(f"  Low threshold : {config.voc_low} ppb")
    print(f"  High threshold: {config.voc_high} ppb")

    print("\nUNKNOWN FIELDS")
    print(divider)
    print(f"  Unknown prefix: {config.unknown_prefix.hex(' ').upper()}")
    if config.response_trailer:
        print(f"  Trailer       : {config.response_trailer.hex(' ').upper()}")

    print("\nTEMPERATURE")
    print(divider)
    print("  Low threshold : Not decoded")
    print("  High threshold: Not decoded")

    print("\nRAW CONFIGURATION")
    print(divider)
    print(f"  Unknown bytes : {config.unknown_prefix.hex(' ').upper()}")
    print(
        "  Humidity bytes: "
        f"{config.humidity_good_to_fair:02X} "
        f"{config.humidity_fair_to_poor:02X} "
        f"{config.humidity_fair_to_good:02X} "
        f"{config.humidity_poor_to_fair:02X}"
    )

    print(separator)


def encode_config_write(config: WaveMiniConfig) -> bytes:
    """Encode a Wave Mini 66 01 configuration write."""

    if len(config.unknown_prefix) != 4:
        raise ValueError("Unknown prefix must be exactly 4 bytes")

    humidity = (
        config.humidity_good_to_fair,
        config.humidity_fair_to_poor,
        config.humidity_fair_to_good,
        config.humidity_poor_to_fair,
    )
    if any(not 0 <= value <= 100 for value in humidity):
        raise ValueError("Humidity thresholds must be between 0 and 100")

    voc = (config.voc_low, config.voc_high)
    if any(not 0 <= value <= 65535 for value in voc):
        raise ValueError("VOC thresholds must be between 0 and 65535")

    return CONFIG_WRITE + config.unknown_prefix + struct.pack(CONFIG_FORMAT, *humidity, *voc)


def update_config(config: WaveMiniConfig, **changes) -> WaveMiniConfig:
    """Create a modified copy without changing the original."""

    valid = set(config.__dataclass_fields__)
    invalid = set(changes) - valid

    if invalid:
        raise ValueError(f"Unknown fields: {sorted(invalid)}")

    return replace(config, **changes)


if __name__ == "__main__":
    captured_response = bytes.fromhex("6600030200003c461e191301c409")
    config = decode_config(captured_response)

    print_config(config)

    print("\nReconstructed write packet:")
    print(encode_config_write(config).hex(" ").upper())

    updated = update_config(config, voc_low=300, voc_high=2000)

    print("\nExample updated write packet:")
    print(encode_config_write(updated).hex(" ").upper())
