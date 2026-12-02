# BLE Inspector

<p align="center">
  <img src="assets/ble-inspector-logo.svg" width="160" height="160" alt="BLE Inspector DP monogram logo">
</p>

BLE Inspector is a read-only Bluetooth diagnostic utility for authorized testing. It discovers Bluetooth Low Energy (BLE) devices and can optionally discover Classic BR/EDR devices on Kali Linux. GATT inventory and characteristic reads are available for BLE devices; Classic devices are listed as discovery-only because Classic Bluetooth uses profile-specific protocols rather than a generic GATT request interface.

> Use this tool only with devices you own or have explicit permission to test. It does not pair, bypass authentication, write to characteristics, or perform any other active attack.

## Features

- BLE discovery by default, with optional Classic BR/EDR inquiry or combined BLE + Classic discovery
- Configurable discovery duration (1–30 seconds; default 8), with up to three bounded retries and recorded per-attempt outcomes
- `--version` and offline `--uuid-info` lookup (including short UUID forms)
- Optional case-insensitive device-name, exact-address, and min/max-RSSI filters; sort by signal or alphabetically
- List-only mode for discovery without connecting
- GATT inventory mode that lists all services, characteristics, properties, handles, and descriptors without reading values
- Interactive selection or CLI-driven device/characteristic selection for repeatable runs
- Optional CLI read count and rate controls with the same hard safety limits
- RSSI display when provided by the BLE backend, with optional strongest-first sorting and minimum-strength filtering
- Optional advertisement inspection: local name, TX power, service UUIDs, manufacturer data, and service data
- Human-readable names for standard Bluetooth service, characteristic, and descriptor UUIDs
- One to ten GATT reads per run
- Configurable rate from greater than 0 through **1 read per second**
- Start-to-start rate limiting, with no burst or millisecond-rate mode
- Read-only GATT operations
- Clean disconnection through Bleak's asynchronous context manager
- Hex output plus readable UTF-8 preview when the data is printable text
- Conservative decoding for standard Battery Level, Temperature, and Humidity characteristics, alongside the raw bytes
- RSSI signal-quality labels, plus scan totals for discovered, matched, and filtered devices
- Service UUID filter for narrowing the readable-characteristic list; short and canonical UUID forms match
- Characteristic handles shown during selection and summarized GATT inventory counts
- Read summary with successful, changed, and unchanged counts plus min/average/max latency
- Optional early stop after a configured number of consecutive unchanged values
- Per-read latency and whether the value changed from the prior read
- Optional JSON, Markdown, read CSV, and GATT inventory CSV reports
- Configurable connection timeout (1–60 seconds)
- `--kali-check` read-only preflight covering distro, Python, Bleak, venv, BlueZ tools/service, adapter discovery/power, rfkill, and D-Bus
- Scan, connection, and read error handling
- Graceful cancellation with `Ctrl+C`

## AI build prompt

For a reusable, safety-bounded prompt to create or extend this utility, see
[`AI_BUILD_PROMPT.md`](AI_BUILD_PROMPT.md). It specifies read-only GATT behavior,
10-read and 1-read/second limits, optional diagnostics/reporting features, and
explicitly excludes millisecond-rate requests and intrusive operations.

## Requirements

- Kali Linux
- Python 3
- BlueZ
- A working Bluetooth adapter
- [Bleak](https://github.com/hbldh/bleak)

## Install on Kali Linux

```bash
sudo apt update
sudo apt install -y bluez python3-venv
sudo systemctl enable --now bluetooth

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip bleak
```

### Optional Classic BR/EDR discovery

Classic discovery uses the optional PyBluez package. On Kali, install it from apt
and create a venv that can see the system package:

```bash
sudo apt install -y python3-bluez
python3 -m venv --system-site-packages .venv-classic
source .venv-classic/bin/activate
python -m pip install --upgrade pip bleak
python ble_inspector.py --transport classic --list-only
```

For combined nearby-device discovery, use
`python ble_inspector.py --transport both --list-only`; BLE and Classic scans run
sequentially, so a full attempt can take up to about twice `--scan-time`. If a Classic device is
selected, BLE Inspector labels it discovery-only; it does not connect to SPP,
HID, audio, or other Classic profiles. Profile-level access needs a separate,
explicitly scoped tool. Classic discovery performs a bounded normal inquiry and
may require suitable local Bluetooth permissions.

If the adapter is soft- or hard-blocked, unblock and power it on before scanning:

```bash
rfkill unblock bluetooth
bluetoothctl power on
```

## Run

From the repository directory, with the virtual environment activated:

```bash
python ble_inspector.py
```

### New CLI options

```bash
# Scan for 15 seconds, retry up to three times, then select matching names
python ble_inspector.py --scan-time 15 --scan-attempts 3 --retry-delay 2 --name sensor

# Filter to a signal-strength band and list in name order
python ble_inspector.py --min-rssi -85 --max-rssi -45 --sort-name --list-only

# Resolve a standard UUID offline, without scanning or connecting
python ble_inspector.py --uuid-info 2a19

# Print the installed tool version
python ble_inspector.py --version

# Scan BLE and Classic BR/EDR, without connecting
python ble_inspector.py --transport both --list-only

# Classic BR/EDR only (requires optional PyBluez installation)
python ble_inspector.py --transport classic --list-only

# Find one specific BLE address
python ble_inspector.py --address AA:BB:CC:DD:EE:FF

# Show strongest discovered signals first, hiding devices weaker than -75 dBm
python ble_inspector.py --sort-rssi --min-rssi -75 --list-only

# Allow up to 25 seconds for a normal BLE connection
python ble_inspector.py --connect-timeout 25

# Run ten read-only Kali/Linux/BlueZ readiness checks; do not scan or connect
python ble_inspector.py --kali-check

# Show advertising payload metadata; does not connect
python ble_inspector.py --advertisement-details --list-only

# Discovery only; do not connect
python ble_inspector.py --list-only

# Connect normally and inventory GATT metadata, without reading values
python ble_inspector.py --inventory-only

# Save scan and read details (including timestamps and hex values) as JSON
python ble_inspector.py --json-output reports/session.json

# Limit characteristic selection to the Battery Service, using its short UUID
python ble_inspector.py --service-uuid 180f

# Stop early after two consecutive identical reads (still capped at 10 total)
python ble_inspector.py --reads 10 --rate 1 --stop-after-unchanged 2

# Export read-by-read values, change flags, and latency to CSV
python ble_inspector.py --csv-output reports/reads.csv

# Export the connected device's GATT inventory as a separate CSV
python ble_inspector.py --inventory-only --inventory-csv-output reports/gatt.csv

# Save a human-readable Markdown session summary
python ble_inspector.py --markdown-output reports/session.md

# Select by address and characteristic UUID; still requires connection confirmation
python ble_inspector.py --address AA:BB:CC:DD:EE:FF \
  --characteristic 00002a19-0000-1000-8000-00805f9b34fb --reads 3 --rate 0.5
```

### Markdown report contents

The `--markdown-output` report now contains ten focused sections: (1) session metadata and duration, (2) run configuration, (3) per-attempt scan results, (4) aggregate scan counts, (5) discovered devices, (6) selected device and advertisement data, (7) GATT inventory, (8) selected characteristic, (9) read values and latency/change analytics, and (10) Kali/Linux preflight results with follow-up notes.

Use `python ble_inspector.py --help` to see all options. `--reads` accepts 1–10
and `--rate` accepts values greater than 0 through 1.0; both are validated
before scanning. Scan retries are limited to three and occur only until a
matching device is found. Address-based selection remains confirmation-gated. Name matching is
case-insensitive; address matching is exact. `--sort-rssi` orders devices from
strongest signal to weakest (devices without RSSI appear last). `--min-rssi`
filters weaker or unknown-strength devices. Known Bluetooth UUIDs are shown with
their standard human-readable names. Scan duration is limited to 1–30 seconds,
and connection timeout to 1–60 seconds. JSON reports can include public broadcast
metadata and device identifiers; JSON/CSV reports can also include values read
from the selected characteristic, so store and share reports accordingly.

The program will:

1. Print the project banner and scan for the configured duration (eight seconds by default).
2. Display discovered device names and addresses.
3. Select or automatically identify a device by exact address, then request connection confirmation.
4. Connect normally and display characteristics that support `read`.
5. Select a characteristic and set read count/rate interactively or through CLI options.
6. Print each value as space-separated hexadecimal bytes, read latency, and a change indicator after the first read.
7. Disconnect cleanly when finished or cancelled.

A rate of `1` means one read per second. A rate of `0.5` means one read every two seconds. Rates above `1.0`, including millisecond-rate requests, are rejected.

### Kali preflight checks

`--kali-check` performs ten local, read-only checks: Kali/Linux identity, Python
version, Bleak installation, virtual-environment status, `bluetoothctl` presence,
BlueZ service status, adapter discovery, adapter power state, `rfkill` block state,
and system D-Bus availability. It does not change adapter state, scan, or connect.
Checks are reported as PASS, WARN, FAIL, or SKIP; `--json-output` can save the
results. It never invokes `sudo` automatically.

## Permissions and pairing

Try running the tool as your normal desktop user first. If BlueZ denies access to the Bluetooth adapter, ensure your user has the required local Bluetooth permissions, or invoke the virtual environment's interpreter with elevated privileges:

```bash
sudo .venv/bin/python ble_inspector.py
```

If a device requires pairing or an encrypted connection, complete the device's normal pairing process through Kali/BlueZ. BLE Inspector does not bypass pairing, authentication, or authorization. A read can still fail if the peripheral rejects it, disconnects, or does not support the requested operation.

## Run the tests

With the virtual environment activated:

```bash
python -m unittest discover -s tests -v
```

These tests use mocked BLE devices and do not require a Bluetooth adapter.

## Troubleshooting

- **No devices found:** confirm Bluetooth is powered on, the peripheral is advertising, and the adapter is in range. Check `sudo systemctl status bluetooth` and `bluetoothctl show`.
- **Scan or connection errors:** restart the Bluetooth service with `sudo systemctl restart bluetooth`, then reconnect the adapter or retry the scan.
- **Read errors:** verify that the selected characteristic supports reads and that any required pairing or encryption has been completed.
- **Interrupted run:** press `Ctrl+C`; the client context is closed as the program exits.

## Logo assets

The original logo combines a geometric **DP** monogram with code brackets and abstract radio waves. The layout keeps the important details inside the central area so it remains legible when circular-cropped and displayed at 64×64 pixels.

- `assets/ble-inspector-logo.svg` — full-color vector logo on dark charcoal
- `assets/ble-inspector-logo-transparent.svg` — full-color vector logo on transparency
- `assets/ble-inspector-logo-mono.svg` — single-color vector variation on transparency
- `assets/ble-inspector-avatar.png` — 512×512 raster avatar

No GitHub Octocat, Kali Linux dragon, Bluetooth SIG logo, or other existing brand artwork is used.

### Reusable AI prompt

> Create an original, polished GitHub profile avatar and project logo for developer Dinesh Patro and a BLE diagnostic project called BLE Inspector. Use a simple geometric “DP” monogram with subtle abstract radio-wave and code-bracket elements. Make it clean and recognizable when cropped to a circle and displayed at 64×64 pixels. Use a dark charcoal background with electric cyan and violet accents, plus a monochrome variation. Deliver a crisp vector-style design with a transparent-background option. Do not use the official GitHub Octocat, Kali Linux dragon, or Bluetooth SIG logo, and do not imitate existing brand artwork.

## Project links

- GitHub: <https://github.com/mrdineshpathro>
- Instagram: <https://www.instagram.com/mr_dineshpatro>
- Buy Me a Coffee: <https://buymeacoffee.com/mrdineshpatro>

## License

This project is available under the [MIT License](LICENSE).
