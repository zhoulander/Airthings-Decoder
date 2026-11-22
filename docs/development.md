# Development

## Source layout

The project is organized around shared BLE behavior, model-specific implementations, history storage, and local data serving.

| File or directory | Responsibility |
|---|---|
| `WaveGeneric.py` | Shared BLE discovery, connection, sensor access, ACP collection, generic history transfer, and persistence integration |
| `WaveMini.py` | Wave Mini characteristics, live sensor decoding, ACP decoding, configuration operations, and history protocol |
| `WavePlus.py` | Wave Plus characteristics, live sensor decoding, ACP commands, configuration operations, metadata, and history protocol |
| `WaveMiniConfig.py` | Wave Mini configuration encoding/decoding |
| `WavePlusConfig.py` | Wave Plus configuration encoding/decoding |
| `HistoryStore.py` | Persistent history merging and deduplication |
| `AirthingsAPI.py` | Local read-only API over stored Decoder data |
| `devices.json` | Device configuration/registry used by the project |
| `history/` | Per-device stored history and ACP data |
| `dashboard/` | Local dashboard application |

The exact set of files may evolve. Update this table when the source layout changes.

## Model separation

`WaveGeneric` owns reusable transport and collection behavior. Device classes provide model-specific hooks and constants.

Examples of model-specific behavior include:

- Sensor characteristic UUID and data format.
- ACP characteristic UUID and command.
- History data characteristic UUID.
- History packet length and validation.
- History request construction.
- History packet identity.
- History packet decoding.
- Configuration protocol.

Do not move a model-specific packet layout into the generic class merely because another model has a similarly named field.

## Development workflow

1. Capture or obtain a raw packet from the target device.
2. Preserve the complete packet, including command/status bytes where present.
3. Identify the packet length and candidate field boundaries.
4. Compare multiple packets or controlled before/after changes.
5. Implement the smallest model-specific decoding change.
6. Test against the captured packet and, when possible, the physical device.
7. Confirm that raw data remains available in the output.
8. Update the relevant protocol document and evidence status.

## Testing principles

- Test Wave Mini and Wave Plus independently.
- Validate exact packet lengths before unpacking fixed-size structures.
- Check endianness explicitly.
- Keep raw bytes in saved ACP/history records.
- Test short, malformed, and unexpected responses.
- Confirm that notification subscriptions are cleaned up after success and failure.
- Test history deduplication across repeated polls.
- Avoid changing working BLE collection behavior without evidence of a defect.

## Local environment

The implementation uses Python and Bleak for BLE communication. The API service uses FastAPI.

Install and launch commands should be maintained alongside the actual dependency manifest and service configuration. This document intentionally does not prescribe package versions or launch commands without verifying the repository's current environment files.
