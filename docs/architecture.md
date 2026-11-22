# Architecture

## Overview

Airthings Decoder is a local data collection and monitoring system for supported Airthings Wave devices.

It provides an independent alternative to relying on the Airthings cloud service. The system communicates directly with Wave devices over Bluetooth Low Energy (BLE), decodes live measurements and historical data, and stores the results locally.

The project has two primary user-facing interfaces:

- **Airthings Dashboard:** A locally hosted web dashboard designed to provide an Airthings-style view of device measurements, historical trends, device comparisons, outdoor conditions, and collection status. It also manages automatic polling and manual collection jobs.
- **Airthings Local:** A separate custom Home Assistant integration that retrieves stored device and history data through AirthingsAPI.

The overall system consists of device discovery, BLE collection, model-specific decoding, persistent storage, a dashboard backend, and a separate read-only API.

## System architecture

```text
                    Airthings Wave devices
                             |
                      Bluetooth LE
                             |
                +------------+------------+
                |                         |
             FindWave                 QueryWave
                |                         |
          Device discovery          Device querying
          Model identification     Live measurements
          Registry updates         Configuration
                |                  History collection
                |                  Mini ACP collection
                |                         |
                v                         v
                 +-----------------------+
                             |
                       Model classes
                       WaveGeneric
                       WaveMini
                       WavePlus
                             |
                       HistoryStore
                             |
                    Local persistent data
                    devices.json
                    history/*.json
                             |
                +------------+------------+
                |                         |
          dashboard/server.js       AirthingsAPI.py
                |                         |
          Dashboard backend          Read-only HTTP API
                |                         |
          Local Web Dashboard        Airthings Local
                                          |
                                    Home Assistant
```

The dashboard and AirthingsAPI are separate consumers of the Decoder's locally stored data. The dashboard backend additionally manages the collection process by launching QueryWave.

FindWave is a separate discovery utility. It is used to identify devices and populate the device registry; it is not part of the dashboard's recurring polling scheduler.

## Component responsibilities

### FindWave.py — Device discovery

FindWave discovers nearby Airthings Wave devices and adds them to the local device registry.

Its responsibilities include:

- Scanning for BLE advertisements using Bleak.
- Identifying Airthings advertisements using manufacturer company ID `0x0334`.
- Extracting the device serial number from manufacturer data.
- Identifying Wave Mini and Wave Plus devices using their advertised names.
- Optionally verifying the model by connecting and checking its sensor characteristic UUID.
- Creating new device entries or updating existing hardware metadata in `devices.json`.

When an existing device is found, FindWave updates its model, model ID, and Bluetooth address without overwriting existing user settings or a previously assigned device name.

Model verification through a BLE connection is optional and disabled by default.

FindWave is primarily an enrollment and discovery tool. It does not collect historical data or run continuously as part of the dashboard scheduler.

### QueryWave.py — Device querying and collection

QueryWave is the operational device-querying script.

It reads the registered devices from `devices.json` and queries enabled devices using their corresponding model implementations.

For each selected device, it:

1. Scans for the device's RSSI.
2. Connects over BLE.
3. Retrieves live sensor readings.
4. Reads and decodes device configuration.
5. Saves the decoded configuration and update timestamp in `devices.json`.
6. Collects historical readings.
7. Collects ACP history for Wave Mini devices.
8. Disconnects from the device.

QueryWave supports:

- Querying all enabled registered devices.
- Selecting a device by serial number.
- Selecting devices by model when run directly.
- Collecting a configurable history window.
- Collecting all available history with `--full`.

The dashboard launches QueryWave as a separate Python process. It supplies the history window and, when appropriate, a device serial number or full-history flag.

QueryWave uses the shared device classes and HistoryStore rather than implementing model-specific BLE packet handling itself.

### WaveGeneric, WaveMini and WavePlus — Device implementations

`WaveGeneric` contains shared BLE communication and collection infrastructure.

The model-specific implementations provide the protocol behavior required by each device.

- `WaveMini.py` implements Wave Mini characteristics, packet decoding, configuration, history, and ACP functionality.
- `WavePlus.py` implements Wave Plus characteristics, packet decoding, configuration, and history functionality.

The two devices share common infrastructure, but their model-specific packet layouts and protocol behavior remain separate.

### HistoryStore — Persistent history

HistoryStore manages the local persistence of collected historical data.

Its responsibilities include:

- Maintaining per-device history.
- Merging newly collected history with previously stored data.
- Deduplicating blocks and readings.
- Retaining relevant device and retrieval metadata.
- Providing a consistent stored representation for downstream consumers.

History is stored under the project's `history/` directory, with device-specific filenames based on model ID and serial number.

The dashboard and AirthingsAPI read these stored files rather than independently communicating with the BLE devices.

### dashboard/server.js — Dashboard backend and collection manager

The dashboard backend is a Node.js HTTP server that serves the local web interface and provides the dashboard's own API.

Its primary purpose is to make collected Airthings data accessible through a locally hosted interface that resembles the experience of the Airthings dashboard, while keeping data collection and storage local.

It serves static frontend files from `dashboard/public/` and exposes backend functionality through `/api/` routes.

#### Dashboard data and visualization

The backend reads the device registry and stored history files directly.

It provides the frontend with:

- Registered devices and their enabled status.
- Latest available readings.
- Historical measurements.
- Wave Mini ACP data.
- Per-device history and measurement details.
- Historical comparisons between selected devices.
- Collection status and job information.
- Outdoor weather and air-quality conditions.

History records are normalized before being provided to the dashboard. The backend supports stored history represented as arrays, record collections, or blocks containing records.

Individual sample timestamps are preferred over block timestamps. The backend also standardizes timestamp fields and sorts records chronologically.

#### Automatic history polling

The dashboard manages recurring history collection.

The polling interval is configurable through the dashboard settings.

The default interval is 180 minutes (3 hours). When the dashboard server starts, it:

1. Starts the HTTP server.
2. Initializes the history scheduler.
3. Immediately queues a startup history collection.
4. Continues scheduling collection jobs at the configured interval.

The history lookback window is calculated from the polling interval:

`ceil(history_interval_minutes / 60) + 1`

This provides an additional hour of overlap when requesting history, helping ensure that readings are not missed between collection runs.

For example, a 180-minute polling interval produces a four-hour history lookback.

#### Collection job management

The dashboard does not implement BLE communication itself.

Instead, it launches `QueryWave.py` as a child process using the project's Python virtual environment.

Jobs are placed in an in-memory queue and processed sequentially. The backend tracks:

- Job ID and type.
- Target device, when applicable.
- Queued, running, completed, or failed status.
- Creation, start, and completion timestamps.
- Captured standard output and standard error.
- Error information.

The backend exposes job and collector status to the dashboard so the user can monitor collection activity.

Supported operations include:

- Automatic scheduled history collection.
- Immediate startup collection.
- Manual history collection for all enabled devices.
- Manual full-history collection.
- Manual history collection for an individual device.
- Manual full-history collection for an individual device.

A configurable delay is applied between completed jobs before the next queued job starts.

The queue and job state are held in memory; they are not a persistent job database.

#### Device management

The dashboard can update device names and enabled status through its API.

These changes are written back to `devices.json`.

This allows the user to manage the registered device list without manually editing the registry file.

#### Outdoor conditions

The dashboard also provides an outdoor weather and air-quality panel.

It uses the configured outdoor location and retrieves current conditions from Open-Meteo.

Location searches use the public Nominatim geocoding service.

Outdoor data includes available weather measurements, sunrise and sunset, and air-quality measurements such as PM2.5 and ozone.

The backend caches outdoor conditions and geocoding results to reduce unnecessary external requests.

#### Dashboard configuration

The dashboard maintains its own configuration file at:

`dashboard/server_config.json`

Settings include:

- HTTP port.
- History polling interval.
- Delay between collection jobs.
- Outdoor location and coordinates.

This configuration is distinct from the root-level `server_config.json` used by QueryWave for its own collection settings, including RSSI scan timeout and inter-device connection delay.

### AirthingsAPI.py — Home Assistant data API

AirthingsAPI is a separate, local, read-only FastAPI service.

Its primary purpose is to provide an HTTP endpoint for the **Airthings Local Home Assistant integration**.

It reads the device registry and persistent history files created by Airthings Decoder and exposes the stored information through HTTP endpoints.

Its responsibilities include:

- Listing enabled registered devices.
- Reporting whether history files exist.
- Serving stored historical measurements.
- Supporting timestamp filtering.
- Supporting pagination and ascending or descending ordering.

AirthingsAPI does not:

- Connect to BLE devices.
- Discover Airthings sensors.
- Run QueryWave.
- Schedule history collection.
- Decode sensor or configuration packets.
- Modify stored history.

It is a read-only data-serving layer, separate from the dashboard backend.

The dashboard's Node.js API and AirthingsAPI are independent HTTP interfaces. They should not be treated as interchangeable or as the same API.

### Airthings Local — Home Assistant integration

Airthings Local is a separate custom Home Assistant integration.

It retrieves device and historical data from AirthingsAPI and exposes that information to Home Assistant.

The integration depends on a running local AirthingsAPI service and the data collected by Airthings Decoder.

The API contract is documented in `api.md`. The Airthings Local project documents the Home Assistant integration itself.

## Data flow

### Device discovery and enrollment

1. FindWave scans for nearby BLE advertisements.
2. It identifies supported Airthings devices and extracts their serial numbers.
3. It identifies the model using the advertised device name.
4. It optionally verifies the model through a BLE connection.
5. It adds or updates the device in `devices.json`.

### Device collection

1. QueryWave loads registered devices and selects enabled devices.
2. It instantiates the appropriate WaveMini or WavePlus implementation.
3. It connects to the device over BLE.
4. It retrieves live readings and configuration.
5. It collects historical data and, for Wave Mini, ACP history.
6. Model-specific decoders convert protocol packets into structured data.
7. HistoryStore merges and persists collected history.
8. QueryWave disconnects from the device.

### Dashboard operation

1. The Node.js dashboard server starts.
2. Its scheduler queues an initial collection job.
3. The server launches QueryWave as a child process.
4. QueryWave collects data and updates local storage.
5. The dashboard backend reads the updated registry and history files.
6. The frontend displays current readings, historical trends, comparisons, outdoor conditions, and collection status.
7. Subsequent collection jobs are queued according to the configured polling interval or user actions.

### Home Assistant operation

1. AirthingsAPI reads the stored device and history data.
2. It exposes the data through its local HTTP endpoints.
3. Airthings Local requests the API data.
4. The integration exposes the information as Home Assistant entities and associated history.

## Storage and configuration

| File or directory | Purpose |
|---|---|
| `devices.json` | Device registry, enabled status, names, hardware metadata, and decoded configuration |
| `history/` | Persistent per-device history and ACP data |
| `server_config.json` | QueryWave collection settings |
| `dashboard/server_config.json` | Dashboard port, polling interval, job delay, and outdoor location |
| `dashboard/public/` | Dashboard frontend assets |
| `.venv/` | Python virtual environment used by the dashboard to launch QueryWave |

The dashboard and AirthingsAPI both read the same underlying device and history storage.

## Design principles

- Device communication and data collection remain local.
- The dashboard provides a local Airthings-style user experience without requiring the Airthings cloud dashboard.
- Dashboard polling and manual collection use QueryWave rather than duplicating BLE logic in Node.js.
- The Home Assistant API remains a separate read-only service.
- Shared BLE mechanics belong in `WaveGeneric`.
- Model-specific protocol structures belong in their corresponding device implementations.
- HistoryStore owns persistent history merging and deduplication.
- Raw packet data should be retained where practical to support future analysis.
- Unknown protocol fields remain unclassified until evidence supports an interpretation.
- The dashboard API and Home Assistant API have separate responsibilities and documentation.

## Documentation boundaries

- `protocol-methodology.md` describes the reverse-engineering approach and evidence standards.
- `wave-mini-protocol.md` and `wave-plus-protocol.md` describe device-specific protocol behavior.
- `history-format.md` describes shared history collection, storage, timestamps, and deduplication.
- `api.md` documents the HTTP API consumed by Airthings Local.
- The Airthings Local repository documents the Home Assistant integration.
- Dashboard-specific routes, settings, and frontend behavior belong in dashboard documentation or the dashboard source documentation.