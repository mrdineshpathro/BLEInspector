# AI Build Prompt: BLE Inspector

Copy the prompt below into your coding assistant to create or extend this project.

---

Act as a senior Python engineer. Build or upgrade a polished Python 3 command-line **Bluetooth Low Energy (BLE) GATT diagnostic utility** for Kali Linux, using Bleak. Save the main program as `ble_inspector.py`.

## Core workflow

1. Print a clear startup banner with these exact links:
   - `https://github.com/mrdineshpathro`
   - `https://www.instagram.com/mr_dineshpatro`
   - `buymeacoffee.com/mrdineshpatro`
2. Scan for nearby BLE advertisers for a configurable duration (default 8 seconds; enforce a sensible maximum). Optionally support Classic BR/EDR discovery via an optional Kali/PyBluez backend and a `--transport ble|classic|both` selector. Keep GATT reads BLE-only and label Classic results discovery-only unless a specific, authorized Classic profile is explicitly implemented.
3. Display discovered device names, addresses, and RSSI when available. Offer case-insensitive name filtering, exact-address filtering, minimum-RSSI filtering, and optional strongest-signal-first sorting. Include a list-only mode that never connects.
4. Optionally show public advertisement metadata: local name, transmit power, service UUIDs, manufacturer data, and service data. Represent binary payloads as hex in reports.
5. Let the user select a device, show the target clearly, and require explicit confirmation before connecting. Connect only through Bleak's normal APIs, with a bounded configurable timeout.
6. Inspect discovered GATT services, characteristics, properties, handles, and descriptors. Show standard human-readable Bluetooth UUID names when known. Provide an inventory-only mode that connects to inspect metadata but **does not read characteristic values**.
7. In normal read mode, let the user select a characteristic with the `read` property, then issue only read requests. Show the bytes as spaced hex, with a printable UTF-8 preview when appropriate, read latency, and whether each result changed from the previous read. Add conservative decoding for standard Battery Level, Temperature, and Humidity characteristic formats while always retaining and displaying the raw bytes.

## Mandatory rate and operation limits

- Read-only GATT operations only. Never add characteristic writes, descriptor writes, notifications/indications, packet transmission, spoofing, pairing/authentication bypasses, brute force, or arbitrary command execution.
- Hard limit: **1–10 GATT reads total per run**. Validate this both for interactive input and command-line arguments.
- Rate is specified only in **reads per second** and must satisfy `0 < rate <= 1.0`. Use monotonic-clock pacing so request start times are at least `1 / rate` seconds apart.
- Do not implement a per-millisecond mode or accept millisecond-rate inputs. Reject values above 1 read/second and inputs expressed in milliseconds with a clear explanation. Never translate a millisecond value into a faster rate.
- Keep the connection confirmation even when device/characteristic/count/rate are supplied as CLI options.

## CLI and reporting features

Provide clear `--help` text and support suitable options such as:

- `--scan-time`, bounded `--scan-attempts`/`--retry-delay`, `--name`, `--address`, min/max RSSI filters, and RSSI/name sorting
- Offline `--uuid-info` lookup and a `--version` flag
- `--list-only`, `--inventory-only`, `--advertisement-details`, and a read-only `--kali-check` preflight for ten OS/BlueZ/adapter readiness items
- `--connect-timeout`, `--service-uuid`, `--characteristic`, `--reads`, and `--rate`
- Optional stop-after-unchanged threshold that can only reduce the requested read count
- Optional JSON, Markdown, read-result CSV, and GATT-inventory CSV reports with timestamps and useful metadata; Markdown should summarize session/configuration, scan attempts/results, devices/advertisements, GATT inventory/selection, read analytics, and Kali preflight follow-ups

Validate all numeric bounds before performing BLE operations. Reports may contain device identifiers, advertisement payloads, and characteristic values; document this and handle file errors gracefully.

## Reliability and quality

- Use Bleak's asynchronous context manager so the connection is closed cleanly on success, errors, and cancellation.
- Handle scan, connection, inventory, and individual read failures without losing already-collected report data.
- Handle Ctrl+C cleanly. Do not print stack traces for expected BLE failures.
- Keep the interface readable and the code split into small, testable functions.
- Include Kali setup and run instructions (BlueZ, Python virtual environment, and `pip install bleak`); document optional PyBluez/system-package setup for Classic discovery. Pairing, if required, must be performed using the device's normal process.
- Add unit tests with mocked scanners and clients so tests do not require a physical adapter. Test input bounds, rejection of millisecond/over-limit rates, filtering, inventory-only behavior, read pacing/limits, and JSON/CSV output.
- Before finishing, run syntax checks and the complete test suite. Summarize files changed and test results.

Use this utility only with devices the operator owns or is authorized to test. Prefer conservative, transparent diagnostics over adding active or intrusive functionality.
