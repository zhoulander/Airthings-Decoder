# Wave Mini and Wave Plus Protocol Comparison

## Overview

Wave Mini (model ID 2920) and Wave Plus (model ID 2930) share the same broad architecture: BLE sensor characteristics, ACP communication, and historical data notifications.

Their wire formats are not interchangeable. Keep device-specific parsing and history logic in `WaveMini.py` and `WavePlus.py`.

`WaveGeneric.py` provides shared BLE transport and history collection infrastructure. Both models use the shared checkpoint-based catch-up mechanism, while retaining their own request formats, packet validation, and block identity logic.

## Device characteristics

| Characteristic | Wave Mini | Wave Plus |
|---|---|---|
| Model ID | 2920 | 2930 |
| Service UUID | `b42e3882-ade7-11e4-89d3-123b93f75cba` | `b42e1c08-ade7-11e4-89d3-123b93f75cba` |
| Sensor UUID | `b42e3b98-ade7-11e4-89d3-123b93f75cba` | `b42e2a68-ade7-11e4-89d3-123b93f75cba` |
| ACP UUID | `b42e3ef4-ade7-11e4-89d3-123b93f75cba` | `b42e2d06-ade7-11e4-89d3-123b93f75cba` |
| History data UUID | `b42e41c4-ade7-11e4-89d3-123b93f75cba` | `b42e2fc2-ade7-11e4-89d3-123b93f75cba` |

UUIDs are characteristic/service identifiers, not ATT handles. ATT handles are assigned by the GATT database and may vary between connections or devices.

## Live sensor formats

### Wave Mini

Current implementation:

```python
struct.unpack("<HHHHHHLL", raw_data)
```

The packet is 20 bytes. The first 16-bit word is currently unused. The remaining decoded fields include temperature, pressure, humidity, and VOC.

The upstream-style field decomposition `<2B5HLL>` treats the first two bytes as separate byte fields rather than one unused word. The current decoder does not assign meanings to those initial bytes.

Conversions used by the current decoder:

- Temperature: raw / 100 - 273.15 °C
- Pressure: raw / 50 hPa
- Humidity: raw / 100 %
- VOC: raw ppb

### Wave Plus

Current implementation:

```python
struct.unpack("<BBBBHHHHHHHH", raw_data)
```

The packet is 20 bytes and includes humidity, ambient light, radon, temperature, pressure, CO₂, VOC, and additional raw fields.

See the individual model documents for conversions and unresolved values.

## ACP responses

### Wave Mini

The Mini `0x6D` ACP response is 34 bytes total:

- Two-byte response prefix.
- Thirty-two-byte payload.

The payload is unpacked using:

```python
struct.unpack("<2L4B2HL4HL", raw[2:])
```

Confirmed extracted fields include:

- BLE chip identifier.
- Subsystem identifier.
- Ambient-light raw value.
- Illuminance in lux from bytes 22–23, little-endian.
- Battery voltage in millivolts from bytes 26–27, little-endian.
- Device clock from the final four bytes, interpreted as a little-endian Unix timestamp in UTC.

Battery voltage is converted to volts by dividing the millivolt value by 1000.

A device clock value of `0xFFFFFFFF` indicates an unset or invalid timestamp.

The clock can be synchronized using ACP command `0x6F`, followed by a four-byte little-endian Unix timestamp. The device responds with `6F 00`. The `0x6D` response can then be read again to verify the clock.

Clock synchronization is performed when the device clock is invalid or unset, rather than on every poll.

The Mini response structure is not interchangeable with the Plus `0x6D` structure. Preserve the raw response because several fields remain incompletely classified.

### Wave Plus

The Plus `0x6D` response is 30 bytes total:

- Two-byte header.
- Twenty-eight-byte payload.

The payload is unpacked using:

```python
struct.unpack("<L2BH2B9H", raw[2:])
```

It provides elapsed time, device type, illuminance, MSP firmware raw value, battery voltage, and unclassified fields.

The Plus and Mini ACP responses must be parsed independently.

## History

| Property | Wave Mini | Wave Plus |
|---|---|---|
| History packet length | 205 bytes | 230 bytes |
| Records per block | Up to 12 | 12 |
| Sample interval | 5 minutes | 5 minutes |
| Block duration | 1 hour | 1 hour |
| Metadata pre-request | Not used by current Mini collector | `71 54 00` |
| History request | Five-byte model-specific request | Model-specific request |
| Block identity | Block ID + block timestamp | Series start + record number |
| Catch-up mechanism | Shared checkpoint-based catch-up | Shared checkpoint-based catch-up |

Both models use the shared history collection infrastructure in `WaveGeneric.py`, but their packet layouts, request construction, and block identities remain model-specific.

### Mini history

The Mini history packet contains a block ID, record count, timestamp, and up to 12 fixed-size records.

- Record area begins at byte offset 25.
- Each record is 15 bytes.
- Each record represents a five-minute sample.
- A block represents approximately one hour.

The history request is exactly five bytes:

```python
struct.pack("<BHH", 0x01, self.MODE, requested_blocks - 1)
```

The mode is currently `2`. The requested block count is encoded as `requested_blocks - 1`, using a little-endian 16-bit value.

The previous longer request format included additional fields, including `HOURS=168`. Those fields are no longer sent. The shorter five-byte request resolved the observed history-transfer hanging behaviour.

The Mini collector does not use the Plus metadata pre-request.

Block identity uses both the block ID and block timestamp because block IDs can wrap around.

Invalid timestamps (`0` and `0xFFFFFFFF`) are rejected during normal history storage.

### Plus history

The Plus history packet stores measurements in a different layout from the Mini.

The packet tail contains the series start and record number, which together identify a block.

The Plus collector uses the `71 54 00` metadata request to retrieve series information, including the series start and number of records.

The shared catch-up mechanism uses the latest locally stored checkpoint to determine where collection should resume. The Plus-specific metadata and packet identity logic remain in `WavePlus.py`.

## Configuration

Both model implementations expose configuration read/write operations through their respective configuration modules. Their payload formats must be documented and validated independently.

### Wave Mini

Mini configuration handling is implemented in `WaveMiniConfig.py`.

The dedicated ACP configuration response is 14 bytes:

```text
66 00 03 02 00 00 3C 46 1E 19 13 01 C4 09
```

The response contains a four-byte prefix followed by configuration values.

The known configuration fields include:

- Humidity thresholds: 60, 70, 30, and 25.
- VOC thresholds: 275 and 2500.

The threshold values are little-endian. The unknown four-byte prefix is preserved when encoding configuration updates.

The decoder exposes configuration values, humidity bands, printing, encoding, and update functionality. Temperature threshold meanings remain unknown.

The Android generic `66 00` response is 24 bytes and is distinct from the dedicated 14-byte ACP configuration response.

### Wave Plus

Wave Plus configuration fields are documented in [Wave Plus protocol](wave-plus-protocol.md).

Keep the Plus and Mini configuration payloads separate.

## Shared implementation

`WaveGeneric.py` provides reusable BLE transport, device connection, ACP collection, generic history transfer, and persistence integration.

The shared collector uses model-specific hooks for:

- Request construction.
- Packet validation.
- Packet identity.
- Completion response interpretation.
- Per-packet reporting.

Both models use checkpoint-based catch-up. The collector reads the latest stored history checkpoint and requests data from that point rather than relying on a fixed interval lookback.

For the Mini, the checkpoint identifies the latest stored block using its timestamp and block ID. For the Plus, the checkpoint uses its series start and record number.

The collector supports:

- `--catchup` for normal incremental history collection.
- `--full` for full-history collection.
- `--hours` for the legacy interval-based collection option.

Full-history collection remains subject to the model-specific history limits and packet formats.

This keeps common transport and collection behaviour reusable without assuming that the models share packet formats.