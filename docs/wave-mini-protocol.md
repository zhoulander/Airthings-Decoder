# Airthings Wave Mini BLE Protocol

**Model:** Airthings Wave Mini  
**Model ID:** 2920  
**Implementation:** `WaveMini.py`  
**Configuration implementation:** `WaveMiniConfig.py`

## 1. Overview

This document describes the Bluetooth Low Energy (BLE) protocol currently implemented or observed for the Airthings Wave Mini.

It covers:

- Device characteristics
- Live sensor data
- ACP (Additional Control Protocol) responses and commands
- Device clock synchronization
- Configuration reads and writes
- Historical data requests
- History packet structure and decoding
- History catch-up and synchronization
- Packet length validation
- Implementation status and unresolved protocol fields
- Android application's separate generic BLE protocol observations

The Wave Mini is documented independently from the Wave Plus. Similar command bytes or data fields do not necessarily indicate identical packet structures.

Two distinct data-transfer paths have been observed:

1. **Airthings ACP/history protocol:** Uses the Mini's dedicated ACP and history characteristics. This is the protocol currently used by the Python implementation.
2. **Android generic BLE protocol:** Uses a separate vendor-specific BLE service observed in Android captures. Its complete characteristic mapping and command meanings are not yet established.

These protocols should not be treated as interchangeable.

Unknown fields are preserved where practical and are not assigned meanings without supporting evidence.

## 2. Device Characteristics

### 2.1 Airthings Service

The primary Wave Mini service is:

`b42e3882-ade7-11e4-89d3-123b93f75cba`

| Characteristic | UUID | Observed purpose |
|---|---|---|
| Service | `b42e3882-ade7-11e4-89d3-123b93f75cba` | Main Airthings service |
| Sensor data | `b42e3b98-ade7-11e4-89d3-123b93f75cba` | Live sensor values |
| ACP | `b42e3ef4-ade7-11e4-89d3-123b93f75cba` | ACP commands and indications |
| History data | `b42e41c4-ade7-11e4-89d3-123b93f75cba` | Historical data notifications |

The characteristic handles observed during one Python GATT discovery were:

| Handle | Characteristic | Properties |
|---|---|---|
| `0x000D` | Sensor data | Read |
| `0x0011` | ACP | Indicate, Write, Write Without Response |
| `0x0015` | History data | Notify |

Handles are assigned by the BLE connection and should not be treated as permanent identifiers. UUIDs are the stable identifiers.

### 2.2 Additional Generic BLE Service

A separate vendor-specific service was observed during GATT discovery:

`f000ffc0-0451-4000-b000-000000000000`

Its characteristics were:

| Characteristic | UUID | Observed properties |
|---|---|---|
| FFC1 | `f000ffc1-0451-4000-b000-000000000000` | Write, Write Without Response, Notify |
| FFC2 | `f000ffc2-0451-4000-b000-000000000000` | Write, Write Without Response, Notify |
| FFC5 | `f000ffc5-0451-4000-b000-000000000000` | Write Without Response, Notify |

The handles observed during the Python discovery were:

| Handle | Characteristic |
|---|---|
| `0x001A` | FFC1 |
| `0x001E` | FFC2 |
| `0x0022` | FFC5 |

Android captures used different handles:

| Android handle | Observed role |
|---|---|
| `0x0010` | Generic command/response traffic |
| `0x0012` | ACP traffic |
| `0x0014` | Generic data notifications |
| `0x0016` | CCCD descriptor associated with notifications on `0x0014` |

The Android handles have not been conclusively mapped to the FFC1, FFC2, and FFC5 UUIDs. In particular, the mapping of Android handle `0x0010` remains unknown.

Handle `0x0016` is a descriptor, not a characteristic.

The generic service is documented separately because its observed command and response formats differ from the dedicated ACP and history protocol.

### 2.3 Device Information Service

The standard Device Information service was also discovered:

`0x180A`

Observed characteristics include:

| UUID | Field |
|---|---|
| `0x2A23` | System ID |
| `0x2A24` | Model number |
| `0x2A25` | Serial number |
| `0x2A26` | Firmware revision |
| `0x2A27` | Hardware revision |
| `0x2A29` | Manufacturer name |

## 3. Live Sensor Data

The live sensor characteristic returns a 20-byte packet.

### 3.1 Current Decoder

The current implementation uses:

```python
DATA_FORMAT = "<HHHHHHLL"
```

The packet is unpacked as:

```python
(
    unused01,
    temperature,
    pressure,
    humidity,
    voc,
    unused02,
    unused03,
    unused04,
) = struct.unpack(DATA_FORMAT, raw_data)
```

This represents six unsigned 16-bit values followed by two unsigned 32-bit values, all little-endian.

The expected packet length is:

- 6 × 2-byte values = 12 bytes
- 2 × 4-byte values = 8 bytes
- Total = 20 bytes

### 3.2 Field Interpretation

| Field | Conversion | Status |
|---|---|---|
| First 16-bit word | Not exposed | Unclassified |
| Temperature | `raw / 100 - 273.15` °C | Confirmed conversion |
| Pressure | `raw / 50` hPa | Confirmed conversion |
| Humidity | `raw / 100` % | Confirmed conversion |
| VOC | Raw value, ppb | Confirmed |
| Remaining 16-bit word | Not exposed | Unknown |
| First 32-bit word | Not exposed | Unknown |
| Second 32-bit word | Not exposed | Unknown |

### 3.3 Alternative Byte Interpretation

An upstream-style format has also been noted:

```python
struct.unpack("<2B5HLL", raw_data)
```

This separates the first two bytes into individual byte fields instead of interpreting them as one 16-bit word.

The current implementation does not assign meanings to those initial bytes.

Do not change the decoder's field interpretation without validating it against captured packets and device behavior.

## 4. ACP Response

The Mini ACP response provides additional device information beyond the live sensor characteristic.

The complete ACP response to the `0x6D` request is exactly **34 bytes**.

The response consists of:

- A 2-byte command/status prefix.
- A 32-byte payload.

The payload structure was compared against the Airthings upstream struct format and confirmed to match:

```python
struct.unpack("<2L4B2HL4HL", payload)
```

### 4.1 Response Length and Structure

| Component | Offset | Length |
|---|---:|---:|
| Command/status prefix | 0–1 | 2 bytes |
| Airthings payload | 2–33 | 32 bytes |
| **Complete ACP response** | **0–33** | **34 bytes** |

The upstream payload format contains:

- Two unsigned 32-bit values
- Four unsigned 8-bit values
- Two unsigned 16-bit values
- One unsigned 32-bit value
- Four unsigned 16-bit values
- One unsigned 32-bit value

Total payload size: 32 bytes.

The complete response length is validated explicitly by the current implementation:

```python
if len(raw) != 34:
    return {
        "valid": False,
        "error": f"Unexpected ACP response length: {len(raw)}",
    }
```

The first response byte is also checked against the expected ACP command (`0x6D`).

### 4.2 Confirmed Fields

The current implementation decodes the payload using:

```python
values = struct.unpack("<2L4B2HL4HL", raw[2:])
```

The confirmed fields are:

| Field | Source | Status |
|---|---|---|
| BLE chip identifier | `values[1]` | Confirmed extraction |
| Subsystem identifier | `values[8]` | Confirmed extraction |
| Illuminance | `raw[22:24]` | Confirmed measurement, lux |
| Battery voltage | `values[11]` | Confirmed measurement, millivolts |

Battery voltage is also converted to volts:

```python
battery_voltage_v = battery_mv / 1000.0
```

The decoder returns:

```python
{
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
```

The complete raw response is retained as hexadecimal data.

The struct layout establishes the payload size and field positions. It does not establish the meaning of every field. Values that appear to represent sensor readings should not automatically be treated as valid ambient measurements.

### 4.3 ACP Field Interpretation

The current implementation exposes the fields whose extraction and interpretation have been established.

Other fields remain unclassified and should not be assigned meanings without independent evidence.

The ACP response also contains the device clock in its final four bytes. This is described in the next section.

**Implementation note:** The previous decoder used a 28-byte minimum-length check because the fields being extracted at that time did not require the complete payload. That was not the confirmed protocol size. The current implementation correctly enforces an exact 34-byte response and decodes the complete 32-byte payload.

### 4.4 Device Clock and Time Synchronization

The `0x6D` ACP response contains a four-byte device clock value at offsets 30–33.

The value is a little-endian unsigned Unix timestamp in UTC.

| Value | Interpretation |
|---|---|
| Valid Unix timestamp | Device clock value |
| `FF FF FF FF` | Clock unset or invalid |

The Python implementation now checks this value during ACP collection.

If the clock is invalid, the implementation sets it using the `0x6F` command.

The command consists of:

- Command byte: `0x6F`
- Four-byte Unix timestamp, little-endian

Example construction:

```python
timestamp = int(datetime.now(timezone.utc).timestamp())

command = b"\x6F" + struct.pack("<I", timestamp)
```

The device responds with:

```text
6F 00
```

After setting the clock, the implementation reads `0x6D` again and verifies that the returned clock value is valid.

The clock synchronization flow is therefore:

1. Request ACP metadata using `0x6D`.
2. Read the final four bytes as the device clock.
3. If the value is `0xFFFFFFFF`, send `0x6F` with the current UTC Unix timestamp.
4. Check the `0x6F 00` acknowledgement.
5. Read `0x6D` again.
6. Verify the returned clock value.

Clock synchronization is implemented and has been tested successfully on a physical Wave Mini.

The clock is only set when it is detected as invalid or unset. It is not necessary to reset it on every polling cycle.

An earlier test showed that history data could still be returned while the device clock was invalid. After clock synchronization, history packets contained valid timestamps. The exact behavior of previously recorded samples when the clock is corrected has not been fully established.

## 5. Configuration Protocol

The Wave Mini supports configuration reads and writes.

### 5.1 Commands

| Command | Operation |
|---|---|
| `66 00` | Read configuration |
| `66 01` | Write configuration |

Configuration thresholds use little-endian encoding for multi-byte values.

The current configuration implementation is in `WaveMiniConfig.py`.

### 5.2 Read Response Structure

The captured ACP configuration response is 14 bytes.

| Offset | Length | Field | Interpretation |
|---:|---:|---|---|
| 0–1 | 2 bytes | Command | `66 00` |
| 2–5 | 4 bytes | Unknown prefix | Preserved; meaning unresolved |
| 6 | 1 byte | Humidity good-to-fair | Percentage threshold |
| 7 | 1 byte | Humidity fair-to-poor | Percentage threshold |
| 8 | 1 byte | Humidity fair-to-good | Percentage threshold |
| 9 | 1 byte | Humidity poor-to-fair | Percentage threshold |
| 10–11 | 2 bytes | VOC low | Unsigned 16-bit, little-endian |
| 12–13 | 2 bytes | VOC high | Unsigned 16-bit, little-endian |

The four-byte prefix is retained by the implementation so that configuration writes can reproduce it without assigning an unsupported meaning to those bytes.

The 14-byte length is an observed ACP response length. It should not be confused with the separate 24-byte configuration response observed on the Android generic BLE protocol.

### 5.3 Captured Configuration Example

Captured ACP response after setting VOC thresholds to 275 / 2500:

```text
66 00 03 02 00 00 3C 46 1E 19 13 01 C4 09
```

Decoded values:

| Field | Value |
|---|---:|
| Unknown prefix | `03 02 00 00` |
| Humidity good-to-fair | 60% |
| Humidity fair-to-poor | 70% |
| Humidity fair-to-good | 30% |
| Humidity poor-to-fair | 25% |
| VOC low | 275 ppb |
| VOC high | 2500 ppb |

VOC values are decoded as unsigned 16-bit little-endian integers:

```text
13 01 = 275
C4 09 = 2500
```

### 5.4 Humidity Thresholds

The four humidity values define transitions between five displayed air-quality bands.

The implementation orders them as follows:

| Range | Displayed status |
|---|---|
| 0 to poor/fair | Poor |
| Poor/fair to fair/good | Fair |
| Fair/good to good/fair | Good |
| Good/fair to fair/poor | Fair |
| Fair/poor to 100 | Poor |

The decoder validates that the thresholds are in ascending order:

```python
humidity_poor_to_fair <= humidity_fair_to_good
humidity_fair_to_good <= humidity_good_to_fair
humidity_good_to_fair <= humidity_fair_to_poor
```

All values must be between 0 and 100.

These are configuration transition points, not direct humidity measurements.

### 5.5 Configuration Writes

A write packet is constructed using:

```text
66 01
[4-byte unknown prefix]
[4 humidity threshold bytes]
[2-byte VOC low, little-endian]
[2-byte VOC high, little-endian]
```

The implementation preserves the original four-byte prefix when reconstructing a write packet.

Example write packet using the captured configuration:

```text
66 01 03 02 00 00 3C 46 1E 19 13 01 C4 09
```

Validation currently enforces:

- Unknown prefix is exactly four bytes.
- Humidity thresholds are between 0 and 100.
- VOC thresholds are between 0 and 65535.

A configuration write should be followed by a read to verify that the device accepted and persisted the updated values.

### 5.6 Configuration Implementation

`WaveMiniConfig.py` provides:

| Function | Purpose |
|---|---|
| `decode_config(raw)` | Validates and decodes a configuration response |
| `config_to_dict(config)` | Returns dashboard-friendly decoded values |
| `humidity_bands(config)` | Generates the five humidity status bands |
| `print_config(config)` | Displays decoded configuration |
| `encode_config_write(config)` | Reconstructs a configuration write packet |
| `update_config(config, **changes)` | Creates an updated configuration without mutating the original |

The decoder uses:

```python
CONFIG_FORMAT = "<4B2H"
```

This represents four unsigned bytes followed by two unsigned 16-bit little-endian values.

### 5.7 Unknown Configuration Fields

| Field | Current understanding |
|---|---|
| Four-byte prefix | Preserved across writes; meaning unknown |
| Temperature thresholds | Not decoded |
| Optional response trailer | Not established |
| Android generic configuration response | 24 bytes observed; structure not decoded |

Do not discard unknown bytes during a read-modify-write operation.

## 6. History Protocol

The dedicated Mini history characteristic uses the Airthings history protocol.

This is separate from the generic data-transfer protocol observed in Android captures.

### 6.1 Request Parameters

| Property | Value |
|---|---:|
| Packet length | 205 bytes |
| Maximum records per packet | 12 |
| Packet duration | 60 minutes |
| Sample interval | 300 seconds |
| Record start offset | 25 |
| Record size | 15 bytes |
| Mode | 2 |
| `HOURS` constant | 168 |

The `HOURS` value of 168 is retained as a class constant, but it is **not included in the current Mini history request**. Its role in the Mini protocol remains unresolved.

Routine collection previously used three packets. Full-history collection can request up to 5000 packets.

A full-history request can cover approximately 208 days at one packet per hour. Requests beyond available history may produce empty notifications.

### 6.2 Request Construction

The current Mini history request is exactly **5 bytes** and is built as:

```python
struct.pack(
    "<BHH",
    0x01,
    self.MODE,
    requested_blocks - 1,
)
```

The request fields are:

| Offset | Size | Field | Value or meaning |
|---:|---:|---|---|
| 0 | 1 byte | Command | `0x01` |
| 1–2 | 2 bytes | Mode | `2` |
| 3–4 | 2 bytes | Requested packet count | Requested blocks minus one |

The two 16-bit fields use little-endian encoding.

The previous implementation used the longer `"<BHHHH"` structure, appending the `HOURS` value (`168`) and a final zero field. During investigation of a BLE history-collection hang, the request was shortened to the 5-byte `"<BHH"` form. This change resolved the hanging behavior in the tested implementation.

The `HOURS = 168` constant remains in the class, but it is not sent in the current history request.

### 6.3 Command Acknowledgement

The Mini handler reads the reported packet count from the final two bytes using big-endian order:

```python
int.from_bytes(data[-2:], "big")
```

A successful response begins with command `0x01` and status `0x00`.

An observed response was:

```text
01 00 00 01
```

The response count may be smaller than the requested count. Partial transfers are possible, and the implementation must use the actual received data rather than assuming every requested packet will be returned.

### 6.4 Packet Validation

A history packet is accepted when:

- Its length is exactly 205 bytes.
- Its record count byte at offset 3 does not exceed 12.

The current implementation does not reject a packet merely because its block ID is zero.

### 6.5 Block Identity

The block ID is at byte offset 0.

The block timestamp is a little-endian 32-bit value at byte offset 4.

The deduplication identity is:

```python
(block_id, block_timestamp)
```

The timestamp is required because block IDs can wrap.

## 7. History Packet Layout

The Mini history packet is exactly 205 bytes.

| Offset | Size | Interpretation |
|---:|---:|---|
| 0 | 1 byte | Block ID |
| 1–2 | 2 bytes | Unclassified header |
| 3 | 1 byte | Record count |
| 4–7 | 4 bytes | Block timestamp, little-endian |
| 8–23 | 16 bytes | Other header fields, not yet fully classified |
| 24 | 1 byte | Header status |
| 25 onward | 15 bytes × record count | Sample records |

### 7.1 Individual Record Layout

Each record is 15 bytes.

| Relative offset | Size | Field | Interpretation |
|---:|---:|---|---|
| 0 | 1 byte | `flag` | Raw record flag |
| 1–2 | 2 bytes | `temp_raw` | Temperature |
| 3–4 | 2 bytes | `pressure_raw` | Pressure |
| 5–6 | 2 bytes | `rh_raw` | Relative humidity |
| 7–8 | 2 bytes | `voc` | VOC, ppb |
| 9–10 | 2 bytes | `u2` | Unknown |
| 11–14 | 4 bytes | `counter` | Raw counter |

The five 16-bit values are little-endian.

### 7.2 Conversions

- Temperature: `temp_raw / 100 - 273.15` °C
- Pressure: `pressure_raw / 50` hPa
- Humidity: `rh_raw / 100` %
- VOC: raw value, ppb

The flag, unknown value, and counter are retained in decoded records. Their meanings should not be inferred without additional evidence.

### 7.3 Timestamps

The block timestamp is interpreted as a Unix timestamp in UTC.

Sample timestamps are currently calculated as:

```python
timestamp = block_timestamp + index * 300
```

The implementation exposes both Unix timestamps and UTC ISO-8601 strings.

The five-minute spacing is the current decoder's timestamp model. Partial blocks may contain fewer than 12 records; the timestamp calculation uses the actual record index within the packet.

Invalid timestamp values such as `0` and `0xFFFFFFFF` are rejected for normal stored history timestamps. When the device clock is unset, the Mini can still return history data, but those timestamps cannot be treated as valid absolute dates.

## 8. History Collection

The Mini collector supports:

- Requested-duration collection.
- Full-history retrieval.
- Generic BLE transfer through `WaveGeneric`.
- Device acknowledgement handling.
- Packet validation and deduplication.
- Model-specific block decoding.
- Persistent merging through `HistoryStore`.
- Checkpoint-based catch-up from the latest locally stored history block.

### 8.1 Generic Catch-Up

History catch-up is now handled by the shared `WaveGeneric` implementation rather than a Mini-specific lookback calculation.

The collector obtains the latest locally stored history block, formats its checkpoint, and passes that checkpoint to the generic history collector.

The checkpoint format is:

```text
timestamp:block_id
```

The general flow is:

1. Read the latest saved history block.
2. Build the checkpoint using the block timestamp and block ID.
3. Calculate how many blocks are needed since that checkpoint.
4. Request the required history blocks.
5. Decode and validate the received packets.
6. Merge new readings into persistent history storage.

The generic implementation uses the same catch-up mechanism for both Wave Mini and Wave Plus.

This replaces the previous approach of relying on a fixed interval lookback for routine synchronization.

The implementation uses the latest locally saved history block as its synchronization reference. It does not need to probe the device for a separate current-history position before calculating the catch-up request.

### 8.2 Partial Transfers

The number of packets requested is not necessarily the number of packets returned.

Observed Mini transfers have included packets with fewer than 12 records. For example, a packet containing one record and another containing six records were both successfully received.

The collector must therefore:

- Accept valid partial packets.
- Use the actual record count in each packet.
- Deduplicate using block ID and timestamp.
- Preserve existing readings when a later transfer updates an already-known block.
- Avoid inventing readings for missing records.

The device may also return fewer blocks than requested when less history is available.

### 8.3 Full and Routine Collection

The collector supports separate collection modes:

| Mode | Purpose |
|---|---|
| Catch-up | Collect history since the latest saved checkpoint |
| Full | Request a large history range for initial or complete collection |
| Hours | Request history based on a specified duration |

Catch-up is the normal synchronization approach. Full collection remains available when a larger history retrieval is required.

### 8.4 ACP Collection During Polling

ACP collection should remain part of the normal collector workflow.

The ACP collection provides device metadata, battery information, and the clock value used to detect whether clock synchronization is required.

The ACP data is saved separately using the device model ID and serial number:

```text
{model_id}_{serial}_acp.json
```

ACP collection should occur before history collection so that an invalid device clock can be corrected before history timestamps are processed.

## 9. Packet Length Validation

Packet lengths have been checked against captured BLE responses and the structures used by the implementation.

| Packet type | Length | Validation |
|---|---:|---|
| Live sensor | 20 bytes | Matches the current decoder structure |
| ACP payload | 32 bytes | Matches Airthings' upstream struct format |
| Complete ACP response | 34 bytes | Exact length enforced by decoder |
| ACP configuration response | 14 bytes observed | Captured response; decoder accepts the configuration structure |
| History packet | 205 bytes | Exact length enforced by decoder |
| Android generic `0x6D` response | 30 bytes observed | Separate protocol; not decoded |
| Android generic `0x74` response | 10 bytes observed | Separate protocol; meaning unresolved |
| Android generic `0x02 00` response | 14 bytes observed | Separate protocol; meaning unresolved |
| Android generic `0x66 00` response | 24 bytes observed | Separate protocol; structure unresolved |

The ACP payload length is calculated from:

```python
struct.unpack("<2L4B2HL4HL", payload)
```

The resulting size is 32 bytes. Including the two-byte ACP prefix produces the complete 34-byte response.

History packet validation has been tested against physical device responses, including transfers that returned fewer packets or records than requested.

Observed packet lengths should be distinguished from decoder minimum-length requirements. The current ACP decoder enforces the complete 34-byte response, rather than the earlier 28-byte minimum check.

### 9.1 Android Generic Protocol Observations

The Android application also communicates through the separate generic BLE service described in Section 2.2.

The following exchanges were observed on Android command/response handle `0x0010`:

| Request | Observed response | Current understanding |
|---|---|---|
| `72 01 00 00 00 00 00 00 00` | Six-byte response beginning `72 00` | Purpose unknown |
| `6D` | 30-byte response beginning `6D 00` | Different from the 34-byte ACP response |
| `74` | 10-byte response beginning `74 00 01 00 00 00` | Meaning unknown |
| `02 00` | 14-byte response beginning `02 00` | Meaning unknown |
| `66 00` | 24-byte response | Different from the 14-byte ACP configuration response |

The `0x72` request produced responses such as:

```text
72 00 02 02 03 00
```

and:

```text
72 00 02 03 01 04
```

The meaning of the differing values has not been established.

The `0x74` response contains four bytes that resemble a Unix timestamp. However, repeated captures did not behave like a reliable device clock. In one capture, the apparent timestamp moved backwards by approximately 73 seconds over an elapsed interval of only 4.6 seconds.

This value must not be used as the device clock. The confirmed Mini clock source is the final four bytes of the 34-byte ACP `0x6D` response.

The Android generic history transfer also uses a different request/notification sequence.

Observed generic transfer requests included:

```text
01 02 00 00 00 02 00 00 00
```

and:

```text
01 02 00 00 00 09 00 00 00
```

These were followed by notifications on Android handle `0x0014`.

An observed generic completion response on handle `0x0010` was:

```text
01 00 03 00 00 00
```

The generic transfer format has not been fully decoded and should not be confused with the dedicated Mini history request, which currently uses the five-byte `0x01 + mode + packet-count` format.

The Android generic protocol is documented here as observed behavior only. No unconfirmed mapping between Android handles and FFC UUIDs should be treated as established.

## 10. Implementation Status

| Feature | Status |
|---|---|
| Live sensor read | Implemented |
| Live temperature decoding | Implemented |
| Live pressure decoding | Implemented |
| Live humidity decoding | Implemented |
| Live VOC decoding | Implemented |
| ACP response collection | Implemented |
| ACP response length validation | Implemented; exactly 34 bytes |
| ACP payload structure | Confirmed against Airthings struct format |
| ACP BLE chip extraction | Implemented |
| ACP subsystem extraction | Implemented |
| ACP illuminance | Confirmed measurement |
| ACP battery voltage | Confirmed measurement |
| ACP device clock extraction | Implemented |
| Invalid device clock detection | Implemented |
| Device clock synchronization using `0x6F` | Implemented and tested |
| Clock verification after synchronization | Implemented and tested |
| Configuration read | Implemented |
| Configuration write | Implemented |
| Configuration readback verification | Supported by configuration flow |
| Humidity threshold decoding | Implemented |
| VOC threshold decoding | Implemented |
| Unknown configuration prefix preservation | Implemented |
| Temperature threshold decoding | Not implemented |
| History request | Implemented; 5-byte `0x01 + mode + packet-count` request |
| History packet validation | Implemented |
| History packet decoding | Implemented |
| History block identity | Implemented |
| Partial history packet handling | Implemented |
| Generic checkpoint-based catch-up | Implemented for Mini and Plus |
| ACP collection during normal polling | Supported |
| Unknown header/record fields | Preserved; meanings unresolved |
| Android generic protocol capture | Observed |
| Android generic characteristic-to-handle mapping | Unresolved |
| Android generic command decoding | Partially observed; meanings unresolved |

## 11. Open Questions

1. What do the initial live sensor bytes represent?
2. What are the meanings of the remaining live sensor fields?
3. What is the complete semantic mapping of the 32-byte ACP payload?
4. Does the Mini history request's `HOURS` class constant have any effect on history retrieval, or is it unused by the device?
5. What do the history header fields represent?
6. What do the record flag, unknown word, and counter represent?
7. Are timestamps always aligned to the block start plus five-minute intervals, including partial blocks?
8. What do the four configuration prefix bytes represent?
9. Where are the temperature thresholds stored, and how are they encoded?
10. What is the meaning of any configuration response trailer?
11. Are the observed packet layouts consistent across Mini firmware revisions?
12. What is the mapping between Android handles `0x0010`, `0x0012`, and `0x0014` and the FFC1, FFC2, and FFC5 characteristics?
13. What are the meanings of the Android generic `0x72`, `0x74`, and `0x02 00` commands?
14. What is the complete structure of the Android generic 30-byte `0x6D` response?
15. What is the structure of the Android generic 24-byte `0x66 00` response?
16. What do the generic history request fields and completion response represent?
17. Does correcting an invalid device clock affect the timestamps assigned to history data that was recorded before synchronization?

## 12. Research and Validation Guidelines

When investigating additional protocol fields:

- Preserve original raw BLE packets.
- Compare captures before and after changing one setting at a time.
- Record firmware versions and device model IDs.
- Distinguish byte extraction from semantic interpretation.
- Do not assign meanings to unknown values based on a single capture.
- Verify configuration writes through subsequent reads.
- Keep Wave Mini and Wave Plus packet structures separate unless equivalence is demonstrated.
- Keep the dedicated ACP/history protocol separate from the Android generic BLE protocol.
- Do not treat BLE handles as stable identifiers; use UUIDs when identifying characteristics.
- Use the ACP `0x6D` response, not the Android generic `0x74` response, as the confirmed source of the Mini device clock.
- Preserve unknown fields and raw responses so future protocol analysis can revisit them.

A field being successfully unpacked does not establish its meaning.

Unknown bytes should remain preserved and explicitly unidentified until experiments support a reliable interpretation.