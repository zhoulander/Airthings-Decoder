# Usage Examples

Airthings Decoder includes standalone Python examples and a main collection workflow for communicating with supported Airthings Wave devices.

The standalone examples demonstrate individual device operations using the model-specific implementations. The main collector, `QueryWave.py`, provides device discovery, registry management, scheduled polling, ACP collection, and persistent history collection.

## Requirements

Before running an example or the collector:

- Python environment with the project dependencies installed.
- Bluetooth Low Energy (BLE) adapter.
- A supported Airthings Wave device within Bluetooth range.
- Permission for the Python process to access Bluetooth.
- Device registry and collector configuration where required.

The examples and collector use the project's existing device implementations and shared `WaveGeneric` functionality.

## Wave Mini

`UseMini.py` demonstrates communication with an Airthings Wave Mini using the `WaveMini` implementation.

Run:

```bash
python UseMini.py
```

The example demonstrates connecting to a Wave Mini and retrieving device information and sensor data.

Depending on the operations implemented in the example, it can also demonstrate device configuration, history collection, and Mini-specific ACP functionality.

The Wave Mini implementation is responsible for decoding its own sensor packets, configuration responses, and history data.

## Wave Plus

`UsePlus.py` demonstrates communication with an Airthings Wave Plus using the `WavePlus` implementation.

Run:

```bash
python UsePlus.py
```

The example demonstrates connecting to a Wave Plus and retrieving device information and sensor data.

Depending on the operations implemented in the example, it can also demonstrate device configuration and historical data collection.

The Wave Plus implementation handles its own model-specific sensor packets, configuration responses, and history data.

## Main collection workflow

`QueryWave.py` is the main collection entry point. It handles device selection, BLE discovery and connections, ACP collection, and historical data collection.

Run the collector using:

```bash
python QueryWave.py
```

By default, the collector queries registered devices according to the configured settings.

### Device selection

The collector supports selecting devices by serial number or model:

| Option | Purpose |
|---|---|
| `--serial SERIAL` | Query one device by serial number |
| `--model MODEL` | Query all registered devices of a specific model |
| `--force` | Include disabled devices in the selected query |

`--serial` and `--model` are mutually exclusive. Without either option, the collector uses the default registered-device selection.

### History collection modes

The collector supports three mutually exclusive history options:

| Option | Purpose |
|---|---|
| `--catchup` | Retrieve history since the latest locally stored block |
| `--full` | Collect all available history |
| `--hours N` | Collect a history window of N hours, overriding `server_config.json` |

These options cannot be combined in the same invocation.

Normal incremental collection uses `--catchup`. The collector reads the latest stored history checkpoint and requests missing history from that point rather than relying on a fixed lookback interval.

If no history option is specified, the collector uses the configured history window from `server_config.json`.

Checkpoint handling is shared through `WaveGeneric`, while each model retains its own history request format, packet validation, and block identity.

### Additional options

| Option | Purpose |
|---|---|
| `--include-config` | Include device configuration collection |
| `--scan-rssi` | Scan for device RSSI before connecting |
| `--skip-mini-connect-verification` | For Wave Mini only, skip the startup serial read and model/sensor characteristic checks |

### Example commands

Query all registered devices using the configured history settings:

```bash
python QueryWave.py
```

Run incremental history catch-up:

```bash
python QueryWave.py --catchup
```

Collect all available history:

```bash
python QueryWave.py --full
```

Collect the previous 24 hours of history:

```bash
python QueryWave.py --hours 24
```

Query one device by serial number:

```bash
python QueryWave.py --serial 009661
```

Query all devices of a specific model:

```bash
python QueryWave.py --model 2920
```

Include configuration collection and RSSI scanning:

```bash
python QueryWave.py --include-config --scan-rssi
```

Include disabled devices in a full collection:

```bash
python QueryWave.py --full --force
```

### ACP collection

ACP collection retrieves device metadata and information such as battery voltage and device clock state.

ACP metadata collection is part of normal device polling. For the Mini, metadata collection also allows the collector to detect an unset device clock and synchronize it before history collection.

ACP response decoding remains model-specific.

### History persistence

Collected history is stored through `HistoryStore.py` in the project's JSON history files.

The collector handles BLE communication and writes collected data. The API and dashboard consume the stored history independently; they do not perform BLE polling themselves.

## Shared implementation

Both standalone examples and `QueryWave.py` use model-specific classes that inherit shared functionality from `WaveGeneric`.

This allows common BLE communication and collection behavior to be reused while keeping device-specific protocol decoding separate.

The shared implementation provides:

- BLE connection and communication.
- Common ACP collection infrastructure.
- Generic history transfer and catch-up handling.
- Integration with persistent history storage.

Model-specific implementations provide:

- Sensor packet decoding.
- ACP response interpretation.
- History request construction.
- History packet validation and parsing.
- History block identity and checkpoint interpretation.
- Configuration decoding and updates.

## Notes

The standalone `UseMini.py` and `UsePlus.py` scripts are examples for testing individual device operations. They are not replacements for the main collection workflow.

`QueryWave.py` is the primary entry point for normal collection and persistent history updates.

For device discovery, registry management, API access, dashboard operation, and project structure, see:

- [Architecture](architecture.md)
- [Development](development.md)

For protocol details, see:

- [Wave Mini protocol](wave-mini-protocol.md)
- [Wave Plus protocol](wave-plus-protocol.md)
- [Protocol comparison](protocol-comparison.md)
- [History format](history-format.md)