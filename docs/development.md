# Development

## Source layout

The project is organized around device discovery, shared BLE communication, model-specific implementations, history persistence, and local data serving.

| File or directory | Responsibility |
|---|---|
| `FindWave.py` | BLE device discovery, model identification, and device registry enrollment |
| `QueryWave.py` | Operational device querying, live measurements, configuration retrieval, history collection, and ACP collection |
| `WaveGeneric.py` | Shared BLE transport, connection handling, and reusable collection infrastructure |
| `WaveMini.py` | Wave Mini characteristics, live sensor decoding, ACP handling, configuration behavior, and history protocol |
| `WavePlus.py` | Wave Plus characteristics, live sensor decoding, configuration behavior, and history protocol |
| `WaveMiniConfig.py` | Wave Mini configuration encoding and decoding |
| `WavePlusConfig.py` | Wave Plus configuration encoding and decoding |
| `HistoryStore.py` | Persistent sensor and ACP history, SQLite and JSON storage, merging, deduplication, and retrieval metadata |
| `migrate_history.py` | Importing and verifying existing JSON history and ACP data against SQLite |
| `AirthingsAPI.py` | Read-only FastAPI service exposing registered devices and stored history |
| `devices.json` | Device registry, storage backend selection, database path, names, enabled status, hardware metadata, and decoded configuration |
| `history/` | SQLite database and legacy or exported per-device JSON history files |
| `dashboard/server.js` | Node.js dashboard backend, collection scheduler, job queue, device management, and dashboard API |
| `dashboard/public/` | Dashboard frontend assets |
| `dashboard/server_config.json` | Dashboard settings, including port, polling interval, job delay, and outdoor location |
| `server_config.json` | QueryWave collection settings |
| `Airthings Local/` | Separate Home Assistant integration consuming AirthingsAPI |

The exact set of files may evolve. Update this table when the source layout changes.

## Component responsibilities

### Device discovery

`FindWave.py` discovers supported devices and enrolls them in `devices.json`.

It is separate from the recurring collection process. It should not implement historical data collection or persistent history management.

Discovery uses BLE advertisements to identify supported devices and extract their serial numbers. When the advertised name is insufficient to identify a model, the device can be connected to and identified through its GATT characteristics.

Existing device settings, including user-assigned names and enabled status, should be preserved when hardware metadata is updated.

### Device querying and collection

`QueryWave.py` coordinates collection from registered devices.

It selects the appropriate model implementation, performs the requested collection operations, and passes collected data to the shared storage layer.

Its responsibilities include:

- Selecting enabled registered devices.
- Scanning for devices and connecting over BLE.
- Retrieving live sensor readings.
- Collecting and saving device configuration.
- Collecting historical readings.
- Collecting ACP responses for Wave Mini devices.
- Reporting collection results and structured status events.

QueryWave supports individual device selection, catch-up collection, and full-history collection.

Normal history polling uses `--catchup`, which resumes from the latest locally stored checkpoint. `--full` requests a full history collection. The collector should not independently implement model-specific BLE decoding or history persistence.

### Shared BLE behavior and model separation

`WaveGeneric.py` owns reusable BLE transport and collection behavior. Device classes provide model-specific hooks and constants.

Examples of model-specific behavior include:

- Sensor characteristic UUID and data format.
- ACP characteristic UUID and command.
- History data characteristic UUID.
- History packet length and validation.
- History request construction.
- History packet identity.
- History packet decoding.
- Transfer completion interpretation.
- Configuration protocol.

The generic history collector handles the common notification workflow, packet transport, validation, deduplication, and transfer metadata. Model implementations supply the protocol-specific behavior.

Keep shared transport and reusable collection mechanics in `WaveGeneric.py`. Keep protocol-specific behavior in the appropriate model implementation. Do not move a model-specific packet layout into the generic class merely because another model has a similarly named field.

### History persistence

`HistoryStore.py` owns persistent sensor and ACP history.

It supports two storage backends:

- **SQLite:** The active backend, configured through `devices.json`.
- **JSON:** A supported legacy backend and interchange format.

The registry selects the backend and database location:

```json
{
    "storage_backend": "sqlite",
    "database_path": "history/history.db",
    "devices": []
}
```

HistoryStore is responsible for:

- Maintaining per-device sensor history.
- Maintaining per-device ACP history.
- Merging newly collected history with existing data.
- Deduplicating historical blocks and individual readings.
- Maintaining device and retrieval metadata.
- Providing a consistent stored representation for downstream consumers.

History identities are model-specific:

- Wave Mini blocks use block ID and block timestamp.
- Wave Plus blocks use series start and record number.
- Individual readings use their corresponding block identity and record index.

SQLite stores decoded blocks and individual records separately while retaining the original payload data. This supports efficient chronological access without losing the nested block structure or raw packet information.

Other components should use HistoryStore for history persistence rather than independently writing or modifying history data.

### History migration and verification

`migrate_history.py` handles migration from existing JSON history and ACP files into SQLite.

It supports importing existing data and verifying that the SQLite contents match the source files.

Verification checks history blocks, individual records, and ACP responses. Additional records in SQLite are valid when they were collected after the original JSON export, provided the source data is present and matches.

Migration should preserve the original JSON and JSONL source files. Verification should be performed before relying on the migrated database.

### Local data API

`AirthingsAPI.py` provides a read-only FastAPI interface to the device registry and stored history.

It reads `devices.json` and the persistent history maintained by HistoryStore. It does not perform BLE communication, run collection, schedule jobs, or modify stored history.

The API is consumed by both the dashboard backend and Airthings Local.

When changing the API:

- Keep its read-only responsibility.
- Preserve existing endpoint behavior unless a deliberate API change is intended.
- Keep timestamp filtering and pagination consistent.
- Preserve the distinction between individual measurement timestamps and block timestamps.
- Update `api.md` when endpoints, parameters, or response structures change.

### Dashboard backend

`dashboard/server.js` provides the dashboard's Node.js backend.

It is responsible for:

- Serving the dashboard frontend.
- Managing dashboard-specific HTTP routes.
- Reading and updating dashboard-managed device settings in `devices.json`.
- Scheduling automatic collection.
- Launching `QueryWave.py` as a child process.
- Managing the collection job queue and job status.
- Retrieving stored sensor history and ACP data through AirthingsAPI.
- Preparing data for dashboard frontend consumption.

The dashboard backend must not independently read or write persistent history. History access belongs behind AirthingsAPI, while persistence belongs to HistoryStore.

The dashboard frontend communicates with `server.js`, not directly with AirthingsAPI.

### Dashboard collection and polling

The dashboard manages recurring history collection.

The polling interval is configurable through the dashboard settings. The scheduler queues collection jobs and processes them sequentially.

Normal scheduled collection uses QueryWave's checkpoint-based catch-up mode. This retrieves history since the last locally stored checkpoint rather than repeatedly requesting a time-based lookback window.

The dashboard backend:

- Queues an initial collection when the scheduler starts.
- Schedules subsequent collections at the configured interval.
- Launches QueryWave using the project's Python virtual environment.
- Captures standard output and standard error.
- Tracks queued, running, completed, and failed jobs.
- Reports collector status and the next scheduled poll.

Jobs and queue state are held in memory, not in a persistent job database.

A configurable delay can be applied between completed jobs before the next queued job starts.

### Airthings Local — Home Assistant integration

Airthings Local is a separate custom Home Assistant integration.

It retrieves device and historical data from AirthingsAPI and exposes that information to Home Assistant.

Its responsibilities include:

- Creating and managing Home Assistant entities.
- Retrieving current device data.
- Exposing supported sensor measurements.
- Importing historical measurements where supported.
- Managing Home Assistant-specific entity and statistics behavior.

Home Assistant does not need to establish its own BLE connection to retrieve sensor updates. The integration depends on a running AirthingsAPI service and data collected by Airthings Decoder.

## Development workflow

### Protocol investigation and decoding

1. Capture or obtain a raw packet from the target device.
2. Preserve the complete packet, including command and status bytes where present.
3. Identify the packet length and candidate field boundaries.
4. Compare multiple packets or controlled before-and-after changes.
5. Implement the smallest model-specific decoding change.
6. Test against the captured packet and, when possible, the physical device.
7. Confirm that raw data remains available in the output.
8. Update the relevant protocol document and evidence status.

### Collection and storage changes

When changing collection or history behavior:

1. Identify whether the behavior belongs in `QueryWave.py`, `WaveGeneric.py`, or a model-specific implementation.
2. Keep BLE communication and decoding separate from persistent storage.
3. Use HistoryStore for history writes, merging, and deduplication.
4. Test repeated catch-up collection to verify that existing history is not duplicated or lost.
5. Confirm that both Mini and Plus checkpoints resume correctly.
6. Confirm that partial transfers preserve successfully received packets.
7. Verify that sensor history, ACP data, and retrieval metadata remain consistent.
8. Verify that the stored output can still be read by AirthingsAPI.

### Storage changes and migration

When changing HistoryStore or its database schema:

1. Back up the existing SQLite database.
2. Test schema changes against a database copy before using the live database.
3. Preserve existing JSON support unless intentionally removing it.
4. Verify model-specific block and record identities.
5. Test duplicate handling and repeated imports.
6. Run `migrate_history.py --verify` against the intended database.
7. Confirm all devices and ACP responses verify successfully before deploying the change.

Avoid changing storage identities or schema definitions without considering existing stored data and migration compatibility.

### API and dashboard changes

When changing AirthingsAPI or the dashboard:

1. Identify whether the change belongs in the shared read-only API or the dashboard-specific backend.
2. Keep AirthingsAPI independent of BLE collection and dashboard job management.
3. Keep dashboard collection scheduling and job management in `server.js`.
4. Use AirthingsAPI for dashboard access to stored sensor history and ACP data.
5. Test API endpoints and dashboard routes independently.
6. Confirm that the frontend continues to receive the expected response structures.
7. Update the relevant API or dashboard documentation.

## Testing principles

- Test Wave Mini and Wave Plus independently.
- Validate exact packet lengths before unpacking fixed-size structures.
- Check endianness explicitly.
- Keep raw bytes in saved ACP and history records.
- Test short, malformed, and unexpected BLE responses.
- Confirm that notification subscriptions are cleaned up after success and failure.
- Test history catch-up from an existing checkpoint.
- Test initial and full-history collection.
- Test deduplication across repeated polls.
- Confirm that partial transfers do not discard successfully received packets.
- Confirm that ACP responses are persisted and can be retrieved through AirthingsAPI.
- Verify SQLite and JSON storage behavior where applicable.
- Verify migration and database schema changes against a backup.
- Verify API pagination, filtering, ordering, and timestamp handling.
- Test dashboard collection jobs independently of the frontend.
- Confirm that dashboard history requests go through AirthingsAPI.
- Avoid changing working BLE collection behavior without evidence of a defect.

## Local environment

The implementation uses Python and Bleak for BLE communication. The local data API uses FastAPI. The dashboard backend uses Node.js and serves its frontend from `dashboard/public/`.

Python dependencies are managed through the project's `.venv` virtual environment.

The dashboard launches QueryWave using the project's virtual environment rather than relying on the system Python installation.

Python syntax can be checked without running the collector:

```bash
python -m compileall -q \
  AirthingsAPI.py QueryWave.py HistoryStore.py \
  WaveGeneric.py WaveMini.py WavePlus.py \
  WaveMiniConfig.py WavePlusConfig.py \
  FindWave.py migrate_history.py UseMini.py UsePlus.py
```

This checks Python source files only; it does not execute BLE operations or test device connectivity.

Install and launch commands should be maintained alongside the actual dependency manifest and service configuration. This document intentionally does not prescribe package versions or launch commands without verifying the repository's current environment files.

## Documentation maintenance

Keep documentation aligned with the component that owns the behavior:

- `architecture.md` describes the overall system and component relationships.
- `development.md` describes source layout, responsibilities, and development workflow.
- `protocol-methodology.md` describes the reverse-engineering approach and evidence standards.
- `protocol-comparison.md` describes shared protocol behavior and differences between supported devices.
- `wave-mini-protocol.md` and `wave-plus-protocol.md` describe device-specific protocol behavior.
- `history-format.md` describes history collection, storage, timestamps, and deduplication.
- `api.md` documents the read-only HTTP API.
- Dashboard documentation describes dashboard-specific routes, settings, and frontend behavior.
- Airthings Local documentation describes the Home Assistant integration.