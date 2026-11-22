# AirthingsAPI

## 1. Purpose

AirthingsAPI is the local HTTP API developed primarily to provide data to the **Airthings Local Home Assistant integration**.

It acts as the bridge between Airthings Decoder, which handles BLE communication, sensor decoding, history collection and local storage, and Home Assistant, which consumes that data through Airthings Local.

AirthingsAPI is a separate, read-only FastAPI service. It exposes locally stored device information and historical measurements through HTTP endpoints that Airthings Local can access.

Although designed primarily for Airthings Local, the API can also be used by other local applications that need access to the collected Airthings data.

AirthingsAPI does not:

- Connect to BLE devices.
- Discover Airthings sensors.
- Decode BLE packets.
- Request device history.
- Collect sensor measurements.
- Replace HistoryStore.
- Provide the Home Assistant integration itself.

Those responsibilities belong to Airthings Decoder or its consumers.

## 2. Architecture

```text
Wave Mini / Wave Plus
        |
        | BLE
        v
Airthings Decoder
        |
        | devices.json
        | history/*.json
        v
AirthingsAPI (FastAPI)
        |
        | Local HTTP API
        v
Airthings Local (Home Assistant integration)
        |
        v
Home Assistant
```

Airthings Decoder owns device communication, decoding, collection, and persistent history storage.

AirthingsAPI provides read-only access to the stored information. It does not independently communicate with Airthings hardware.

## 3. Data Sources

The API reads files relative to the directory containing `AirthingsAPI.py`.

| File or directory | Purpose |
|---|---|
| `devices.json` | Configured device information |
| `history/` | Persisted device history |
| `history/{model_id}_{serial}.json` | Individual device history |

History filenames are constructed using:

```python
f"{device['model_id']}_{device['serial']}.json"
```

Only devices with:

```json
{
  "enabled": true
}
```

are exposed through the API.

Disabled devices are excluded from device listings and cannot be queried through the history endpoint.

## 4. API Information

| Property | Value |
|---|---|
| Framework | FastAPI |
| Server | Uvicorn |
| API version | 0.5.0 |
| Application title | Airthings API |
| Default bind address | `0.0.0.0` |
| Default port | `8000` |
| Authentication | None implemented |
| Data access | Read-only |
| CORS configuration | No explicit CORS middleware configured |

The API is intended for use on a trusted local network.

**Security note:** The application currently has no authentication or authorization layer. Binding to `0.0.0.0` makes the service listen on all available network interfaces. Network access should therefore be restricted appropriately using firewall rules or other network controls.

## 5. HTTP Endpoints

The current implementation exposes three GET endpoints.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | API health check |
| GET | `/api/devices` | List enabled devices |
| GET | `/api/devices/{serial}/history` | Retrieve stored device history |

There are currently no separate device-detail or latest-readings endpoints.

### 5.1 Health Check

**Endpoint:**

```http
GET /health
```

Returns a basic API health response and current UTC timestamp.

Example:

```json
{
  "status": "ok",
  "timestamp": "2026-11-21T23:00:00+00:00"
}
```

The timestamp is generated when the request is handled.

This endpoint confirms that the API application is responding. It does not verify that every configured device has history available or that the Decoder is actively collecting data.

### 5.2 List Devices

**Endpoint:**

```http
GET /api/devices
```

Returns all enabled devices configured in `devices.json`.

Example:

```json
{
  "devices": [
    {
      "serial": "008654",
      "name": "Living Room",
      "model": "Wave Plus",
      "model_id": 2930,
      "history_available": true
    },
    {
      "serial": "123456",
      "name": "Bedroom",
      "model": "Wave Mini",
      "model_id": 2920,
      "history_available": false
    }
  ]
}
```

Fields:

| Field | Description |
|---|---|
| `serial` | Device serial number |
| `name` | Configured device name, falling back to model name |
| `model` | Device model name |
| `model_id` | Numeric Airthings model identifier |
| `history_available` | Whether the corresponding history file exists |

`history_available` indicates file existence only. It does not guarantee that the file contains records.

Disabled devices are omitted.

### 5.3 Retrieve Device History

**Endpoint:**

```http
GET /api/devices/{serial}/history
```

Returns stored historical measurements for a configured device.

The endpoint supports timestamp filtering, pagination, and ascending or descending ordering.

#### Path Parameter

| Parameter | Required | Description |
|---|---|---|
| `serial` | Yes | Device serial number |

Serial matching is performed using string comparison.

#### Query Parameters

| Parameter | Required | Default | Constraints | Description |
|---|---|---:|---|---|
| `start` | No | None | ISO timestamp | Inclusive lower timestamp boundary |
| `end` | No | None | ISO timestamp | Exclusive upper timestamp boundary |
| `limit` | No | 1000 | 1–10000 | Maximum records returned |
| `offset` | No | 0 | 0 or greater | Number of filtered records to skip |
| `order` | No | `asc` | `asc` or `desc` | Timestamp ordering |

#### Timestamp Filtering

Both `start` and `end` accept ISO-formatted timestamps.

Examples:

```text
2026-11-21T00:00:00Z
2026-11-21T12:30:00+00:00
2026-11-21T12:30:00
```

Timezone-aware timestamps are converted to Unix timestamps.

Timestamps without an explicit timezone are interpreted as UTC.

The boundaries behave as follows:

- `start`: inclusive (`timestamp >= start`)
- `end`: exclusive (`timestamp < end`)

For example:

```http
GET /api/devices/008654/history?start=2026-11-21T00:00:00Z&end=2026-11-22T00:00:00Z
```

Returns records from November 21, excluding any record at exactly midnight on November 22.

#### Ordering

Records are sorted by their numeric `timestamp` field.

Ascending:

```http
GET /api/devices/008654/history?order=asc
```

Descending:

```http
GET /api/devices/008654/history?order=desc
```

Records without a `timestamp` field are skipped.

#### Pagination

Pagination is applied after timestamp filtering and sorting.

Example:

```http
GET /api/devices/008654/history?limit=500&offset=0
```

Next page:

```http
GET /api/devices/008654/history?limit=500&offset=500
```

The response includes `next_offset` to indicate whether another page is available.

#### History Response

Example:

```json
{
  "device": {
    "serial": "008654",
    "name": "Living Room",
    "model": "Wave Plus",
    "model_id": 2930
  },
  "total": 2022,
  "offset": 0,
  "limit": 1000,
  "returned": 1000,
  "next_offset": 1000,
  "records": [
    {
      "timestamp": 1795300000,
      "datetime": "2026-11-21T12:00:00+00:00",
      "temperature": 20.5,
      "humidity": 48.0,
      "pressure": 994.6,
      "co2": 789,
      "voc": 946
    }
  ]
}
```

The record above is illustrative. Actual record fields depend on the stored Decoder history format and device model.

Response fields:

| Field | Description |
|---|---|
| `device` | Device identification information |
| `total` | Number of records after timestamp filtering, before pagination |
| `offset` | Current pagination offset |
| `limit` | Requested maximum page size |
| `returned` | Number of records in this response |
| `next_offset` | Offset for the next page, or `null` if no further records exist |
| `records` | Returned history records |

The API returns stored record dictionaries without applying additional model-specific measurement conversions or restructuring them.

## 6. Error Handling

The API uses FastAPI's `HTTPException` for expected request errors.

| HTTP status | Condition | Response detail |
|---|---|---|
| 400 | Invalid `start` or `end` timestamp | `Invalid timestamp: {value}` |
| 404 | Device does not exist or is disabled | `Device not found or disabled` |
| 404 | Device history file does not exist | `No stored history for this device` |
| 422 | Invalid query parameter or parameter constraint violation | FastAPI validation response |

Example invalid timestamp response:

```json
{
  "detail": "Invalid timestamp: not-a-date"
}
```

Example unknown device response:

```json
{
  "detail": "Device not found or disabled"
}
```

Example missing history response:

```json
{
  "detail": "No stored history for this device"
}
```

FastAPI handles query parameter validation, including:

- `limit` outside the permitted range.
- Negative `offset`.
- Invalid `order` values.
- Invalid query parameter types.

File access errors, malformed JSON, and unexpected internal exceptions are not explicitly converted into custom API error responses by the current implementation.

## 7. Data Responsibilities

Airthings Decoder owns the meaning and structure of device measurements and history.

AirthingsAPI exposes stored data without silently changing model-specific protocol semantics.

In particular:

- Preserve model IDs and serial numbers.
- Preserve timestamps and units.
- Keep Wave Mini and Wave Plus fields distinct.
- Avoid relabeling unclassified fields as known measurements.
- Preserve retrieval and completeness metadata where present in stored records.
- Do not assume every device model exposes identical measurement fields.

The history endpoint returns the stored `records` entries as provided by the JSON file, except that records without timestamps are excluded from the response.

## 8. Startup and Configuration

The API can be started directly through its Python entry point:

```bash
python3 AirthingsAPI.py
```

The script starts Uvicorn with:

```python
uvicorn.run(
    "AirthingsAPI:app",
    host="0.0.0.0",
    port=8000,
    reload=False,
    log_config=None,
)
```

The service listens on port `8000` on all network interfaces.

The application object is also exposed as:

```python
app
```

This allows the service to be started through an ASGI server, for example:

```bash
uvicorn AirthingsAPI:app --host 0.0.0.0 --port 8000
```

The current implementation does not define environment-variable configuration for the bind address, port, storage paths, or authentication.

## 9. Home Assistant Integration

Airthings Local is a separate Home Assistant custom integration that consumes AirthingsAPI.

The expected data flow is:

```text
Airthings Decoder
        |
        v
Local JSON history
        |
        v
AirthingsAPI
        |
        v
Airthings Local
        |
        v
Home Assistant entities
```

Airthings Local requires:

1. Airthings Decoder to be installed and configured.
2. The Decoder's collection and storage process to be operating.
3. AirthingsAPI to be running and reachable from Home Assistant.
4. The API base URL to be configured correctly in the integration.

The Home Assistant integration is responsible for consuming API responses and exposing the data as Home Assistant entities.

The integration's README should describe this dependency and link to the Decoder documentation rather than duplicate the complete API specification.

## 10. Current API Limitations

The current implementation intentionally has a small scope.

| Feature | Status |
|---|---|
| Health endpoint | Implemented |
| Enabled device listing | Implemented |
| History retrieval | Implemented |
| Start/end timestamp filtering | Implemented |
| Pagination | Implemented |
| Ascending/descending ordering | Implemented |
| Device detail endpoint | Not implemented |
| Latest readings endpoint | Not implemented |
| History write endpoint | Not implemented |
| Device configuration endpoint | Not implemented |
| BLE communication | Not implemented |
| Authentication | Not implemented |
| Explicit CORS configuration | Not implemented |
| Custom error handling for storage failures | Not implemented |

## 11. API Contract Ownership

`AirthingsAPI.py` is the source of truth for:

- HTTP routes.
- HTTP methods.
- Query parameters.
- Request validation.
- Response schemas.
- Error responses.
- Service startup and configuration.

Whenever the API changes, update this document and the Airthings Local integration documentation together.

Do not infer API routes from `dashboard/server.js`. The dashboard server is a separate application and may expose unrelated routes.

---

**Project principle:** AirthingsAPI is a lightweight, read-only interface to locally collected Airthings data. BLE communication, device-specific decoding, history collection, and persistent storage remain responsibilities of Airthings Decoder.