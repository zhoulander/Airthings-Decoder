# Airthings Wave Plus BLE Protocol Reverse Engineering — Working Notes

## Objective

Reverse-engineer the Airthings Wave Plus Bluetooth Low Energy (BLE) protocol so we can implement device communication, configuration decoding, and history retrieval in our own Python decoder.

We are using Android Bluetooth HCI snoop captures, extracted with Wireshark/tshark, and comparing app writes against device responses.

## Capture setup

- Android phone: Solana Mobile Seeker
- BLE device advertisements appear as `TexasInstrum_*`
- Current Wave Plus connection: `TexasInstrum_14:16:60`
- Main ACP communication ATT handle: `0x0010`
- Notifications/indications and ATT handles are connection-specific; do not assume handles are universal across devices.
- Extracted files:
  - `btsnoop_hci.log.txt`
  - `btsnoop_hci.log.last.txt`

## Confirmed Wave Plus commands

| Command | Current interpretation |
|---|---|
| `0x6D` | Query 2 / device status |
| `0x66 00` | Read configuration |
| `0x66 01` | Write/update configuration |
| `0x01 02...` | History request |
| `0x74` | Unknown synchronization/status operation |
| `0x72 01...` | Unknown request |
| `0x02 00` | Unknown query |

## Configuration protocol — major discovery

The `66 00` command returns a configuration response beginning with `66 00`.

Example response:

`66003c461e196e001301fa00d007bc024c044320ffffffff`

The app writes configuration using `66 01`, followed by the configuration fields.

Example write:

`66013c461e196e001301fa00d007bc024c044320`

The device subsequently returns the updated configuration in response to `66 00`.

This strongly establishes:
- `66 00` = configuration read
- `66 01` = configuration write

## Decoded configuration fields

The configuration payload appears to have this structure:

| Offset from start of packet | Size | Value | Meaning |
|---|---:|---:|---|
| 2 | 1 byte | 60 | Humidity: good → fair |
| 3 | 1 byte | 70 | Humidity: fair → poor |
| 4 | 1 byte | 30 | Humidity: fair → good |
| 5 | 1 byte | 25 | Humidity: poor → fair |
| 6 | 2 bytes | 110 | Radon low threshold |
| 8 | 2 bytes | 275 | Radon high threshold |
| 10 | 2 bytes | 250 | VOC low threshold |
| 12 | 2 bytes | 2000 | VOC high threshold |
| 14 | 2 bytes | 700 | CO₂ low threshold |
| 16 | 2 bytes | 1100 | CO₂ high threshold |
| 18 | 2 bytes | 0x2043 | Unknown |

The 16-bit values are little-endian.

Humidity transition meanings were explicitly supplied by the user:
- Poor → Fair = 25
- Fair → Good = 30
- Good → Fair = 60
- Fair → Poor = 70

The four humidity bytes are therefore confirmed.

The radon, VOC, and CO₂ field mappings are strongly supported by the exact values the user configured and the before/after packet comparisons.

The final `43 20` field is still unknown. Do not assume it is a temperature setting.

## Configuration changes observed in the capture

The user changed:
- Radon low: 100 → 110
- Radon high: 250 → 275
- CO₂ low: 800 → 700
- CO₂ high: 1000 → 1100
- VOC thresholds: 250 / 2000
- Humidity thresholds: 25 / 30 / 60 / 70

Observed packet progression:

1. Frame 515: original configuration included radon 100 / 200, CO₂ 800 / 1000.
2. Frame 749: radon high appears as 250.
3. Frame 1393: radon high appears as 275.
4. Frame 1691: radon low becomes 110 and CO₂ becomes 700 / 1100.

This suggests the app performs configuration synchronization in stages.

## Temperature thresholds — unresolved

The user also changed:
- Temperature low: 18°C → 16°C
- Temperature high: 26°C → 27°C

These changes may have occurred in a different app session.

The current capture's complete list of writes to `TexasInstrum_14:16:60` does not reveal an obvious separate temperature-setting command or values corresponding to 16 and 27.

The `66 01` configuration structure does not contain obvious temperature fields.

Possible explanations:
- Temperature thresholds use a different command.
- They are stored in a different characteristic.
- They are encoded in another format.
- The temperature changes were made in a different session and are absent from this capture.

Do not invent temperature field offsets or assign the unknown `43 20` field to temperature without evidence.

## History retrieval — previously established

Wave Plus history requests use:

`01 02 00 00 00 00 00 00 00`

The requested history-hours field is little-endian. An hours value of zero requests one block; hours = 3 requests four blocks.

Android receives history data as notifications and a packet-count acknowledgement as an indication.

Our Python implementation already successfully retrieves and decodes history. Do not unnecessarily rewrite the working history collector.

## Next investigation

1. Find a capture from the session where temperature thresholds were changed.
2. Compare all app writes before and after those changes.
3. Look for another command or characteristic carrying temperature settings.
4. Investigate the unknown `43 20` field separately.
5. Continue decoding `74`, `72`, and `02 00` only when there is a useful before/after comparison.

## Important methodology

- Distinguish confirmed fields from hypotheses.
- Compare exact packets before and after a single setting change whenever possible.
- Keep Wave Plus and Wave Mini protocol structures separate.
- Do not confuse ATT handles with characteristic UUIDs.
- Do not assume that identical command bytes have identical meanings across different Airthings models.
- Prefer local tshark extraction and pasted terminal output over uploading large binary captures.