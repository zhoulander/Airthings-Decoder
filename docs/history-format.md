# History Collection and Storage

## Overview

Wave Mini and Wave Plus use different history packet formats, but share generic BLE transfer and persistent storage infrastructure.

`WaveGeneric.collect_history()` handles the common notification workflow. Each model supplies its own request builder, packet validation, identity function, completion interpretation, and decoder.

## Generic collection responsibilities

The shared collector:

1. Validates the requested block count.
2. Builds a model-specific request.
3. Connects to the device if needed.
4. Subscribes to the command and history characteristics.
5. Sends the request.
6. Receives command responses and history notifications.
7. Validates packets.
8. Deduplicates packets using model-specific identity.
9. Waits for the expected completion condition or timeout.
10. Stops notifications and disconnects if it opened the connection.
11. Returns raw packets and transfer metadata.

The generic collector does not decode model-specific history measurements.

## Model-specific behavior

| Behavior | Wave Mini | Wave Plus |
|---|---|---|
| Packet size | 205 bytes | 230 bytes |
| Block identity | Block ID + timestamp | Series start + record number |
| Records per block | Up to 12 | 12 |
| Sample interval | 300 seconds | 300 seconds |
| Metadata preflight | Not used by current collector | Required |
| Completion | Device acknowledgement may confirm fewer available packets | Unique packet notifications determine received blocks; six-byte acknowledgement is not completion |

## Duplicate handling

A block identity must remain stable across repeated retrievals.

- Mini uses `(block_id, block_timestamp)` because the short block ID can wrap.
- Plus uses `(series_start, record_number)`.

HistoryStore merges decoded blocks and avoids storing the same logical block repeatedly.

## Timestamps

Both implementations currently model 12 five-minute samples per hourly block.

- Mini timestamps derive from the block timestamp.
- Plus timestamps derive from series start plus record number multiplied by 3600 seconds.

Timestamps are represented as Unix seconds and UTC ISO-8601 strings.

## Persistent storage

History is stored per model and serial number, for example:

```text
history/
  2920_<serial>.json
  2930_<serial>.json
  2930_<serial>_acp.json
```

The exact output file set depends on which collection operations have been run.

HistoryStore retains:

- Device metadata.
- Retrieval metadata.
- Decoded blocks.
- Decoded individual records.
- Cumulative unique block and record counts.

Raw packet hex is retained in decoded block records to support later re-analysis.

## Transfer completeness

Do not conflate these conditions:

- The device accepted a request.
- The device reported a packet count.
- The expected number of notifications arrived.
- The expected number of unique blocks arrived.
- The transfer timed out.

For Wave Plus, the six-byte acknowledgement reports packet count but is not a transfer-completion notification.

For Wave Mini, the command response can report the number of available packets and may confirm completion even when fewer packets exist than the requested maximum.

## Partial results

The generic collector can return packets received before a timeout. Callers should preserve transfer metadata so downstream users can distinguish complete history from partial retrieval.
