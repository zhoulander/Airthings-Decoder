# History Collection and Storage

## Overview

Wave Mini and Wave Plus use different history packet formats but share generic BLE transfer and persistent storage infrastructure.

`WaveGeneric.collect_history()` handles the common notification workflow. Each model supplies its own request builder, packet validation, packet identity, completion interpretation, and decoder.

The generic collector handles packet transport and collection metadata. Model-specific implementations decode history packets into structured blocks and individual measurements.

`HistoryStore` manages persistent storage, merging, and deduplication for sensor history and ACP responses. It supports JSON and SQLite backends.

The active backend is configured through `devices.json`. The current deployment uses SQLite.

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

HistoryStore uses model-specific keys when merging and storing history.

Individual record identities also include their parent block identity:

- Mini: `(block_id, block_timestamp, index)`
- Plus: `(series_start, record_number, index)`

This prevents records from different blocks from being incorrectly treated as duplicates.

HistoryStore merges newly collected data with existing data rather than replacing the entire history. Repeated retrievals therefore do not create duplicate logical blocks or records.

Blocks are ordered by `block_timestamp`. Individual records are ordered chronologically using their measurement timestamps.

## Timestamps

Each individual history measurement has its own timestamp. All measurements within the same history block also share a block timestamp.

These fields represent different things and must not be treated as interchangeable.

| Field | Meaning |
|---|---|
| `timestamp` | Unix timestamp of the individual measurement |
| `timestamp_utc` | UTC ISO-8601 representation of the individual measurement timestamp |
| `block_timestamp` | Unix timestamp identifying the history block's time anchor |
| `block_time_utc` | UTC ISO-8601 representation of the block timestamp |

Both models contain up to 12 five-minute measurements per hourly block.

### Wave Mini

The Mini packet provides the block timestamp directly.

Individual measurement timestamps are derived from that block timestamp and the record's index:

`timestamp = block_timestamp + (index × 300)`

The first measurement has index `0` and therefore uses the block timestamp itself.

The twelfth measurement has index `11` and occurs 3,300 seconds after the block timestamp.

Each decoded measurement stores its own `timestamp` and `timestamp_utc`, while retaining the shared `block_timestamp` and `block_time_utc`.

### Wave Plus

Plus derives the beginning of each hourly block from the series start and record number:

`block_timestamp = series_start + (record_number × 3600)`

Individual measurement timestamps are then calculated from the block timestamp and record index:

`timestamp = block_timestamp + (index × 300)`

The first measurement uses the block timestamp. The twelfth measurement occurs 3,300 seconds later.

Decoded records retain both their individual measurement timestamps and the shared block timestamp. Series start and record number are also retained as block metadata.

### Timestamp handling

All timestamps are represented as Unix seconds and UTC ISO-8601 strings.

Use `timestamp` when working with individual measurements, including:

- Chronological ordering of measurements.
- Time-range filtering.
- Determining the latest measurement.
- Comparing measurements across devices.

Use `block_timestamp` when working with history blocks, including:

- Block ordering.
- Block identity and deduplication.
- Preserving the original history grouping.

Do not use `block_timestamp` as a replacement for an individual measurement's `timestamp`. Doing so would assign every measurement in a block the same time and produce incorrect historical ordering and comparisons.

## Persistent storage

HistoryStore supports two storage backends:

- **JSON:** Stores device history in JSON files and ACP responses separately in JSONL files.
- **SQLite:** Stores device metadata, history blocks, individual records, retrieval metadata, and ACP responses in a database.

The backend is configured through `devices.json`:

```json
{
    "storage_backend": "sqlite",
    "database_path": "history/history.db",
    "devices": []
}
```

JSON remains the default backend when storage configuration is absent.

### SQLite structure

The SQLite database contains the following logical tables:

| Table | Purpose |
|---|---|
| `devices` | Device metadata |
| `history_blocks` | Decoded history blocks and raw block payloads |
| `history_records` | Individual decoded measurements |
| `retrievals` | Collection and retrieval metadata |
| `acp_responses` | Individual ACP responses |

History is associated with a device using its model ID and serial number.

Block and record identities are enforced through database primary keys, preventing duplicate logical history entries.

ACP responses are stored separately from sensor history.

### JSON storage

The JSON backend retains the original file-based structure:

```text
history/
    2920_<serial>.json
    2930_<serial>.json
    2920_<serial>_acp.json
    2930_<serial>_acp.json
```

The exact output file set depends on the device and which collection operations have been run.

History documents preserve both the nested block structure and the individual records used for chronological access and analysis.

ACP responses are stored in JSON Lines (JSONL) format, with each response represented as an individual JSON object.

### Migration

`migrate_history.py` supports importing existing JSON history and ACP data into SQLite and verifying the resulting database.

Migration does not require deleting or modifying the original JSON source files.

Verification checks that all source history and ACP responses are represented in SQLite. SQLite may contain additional blocks or measurements collected after the original JSON files were created.

Raw packet hex is retained in decoded history data to support later re-analysis.

## API access

`AirthingsAPI.py` provides read-only access to stored history and device data.

The API reads from the configured HistoryStore backend and does not initiate BLE connections or collect history itself.

This keeps BLE collection separate from API access and prevents API requests from interfering with the collector.

The dashboard and Home Assistant integration consume data through the API rather than communicating directly with the BLE devices.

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

The generic collector can return packets received before a timeout.

Callers should preserve transfer metadata so downstream users can distinguish complete history from partial retrieval.

Successfully received packets should remain available for storage even when a transfer is incomplete.

A later collection can retrieve additional history, with HistoryStore merging and deduplicating the new data against existing history.

This allows collection to resume without replacing previously stored history or requiring a complete re-download.