#!/usr/bin/env python3
"""Read-only BLE GATT inspector for authorized testing."""

import argparse
import asyncio
import csv
import importlib.metadata
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from pathlib import Path

from bleak import BleakClient, BleakScanner
from bleak.uuids import uuidstr_to_str

MAX_READS = 10
MAX_READS_PER_SECOND = 1.0
MIN_SCAN_SECONDS = 1.0
MAX_SCAN_SECONDS = 30.0
APP_VERSION = "1.1.0"


def print_banner():
    print("=" * 72)
    print("BLE GATT Read-Only Inspector")
    print("Use only with devices you own or are authorized to test.")
    print("GitHub:       https://github.com/mrdineshpathro")
    print("Instagram:    https://www.instagram.com/mr_dineshpatro")
    print("Buy me a coffee: buymeacoffee.com/mrdineshpatro")
    print("=" * 72)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Discover BLE and optional Classic Bluetooth devices; read GATT characteristics on BLE only."
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {APP_VERSION}",
    )
    parser.add_argument(
        "--transport",
        choices=("ble", "classic", "both"),
        default="ble",
        help="Bluetooth discovery type: BLE, Classic BR/EDR, or both (default: ble)",
    )
    parser.add_argument(
        "--scan-time",
        type=float,
        default=8.0,
        metavar="SECONDS",
        help="scan duration from 1 to 30 seconds (default: 8)",
    )
    parser.add_argument(
        "--scan-attempts",
        type=int,
        default=1,
        metavar="N",
        help="bounded scan attempts when no devices match (1 to 3; default: 1)",
    )
    parser.add_argument(
        "--retry-delay",
        type=float,
        default=1.0,
        metavar="SECONDS",
        help="pause between scan attempts (0.2 to 10 seconds; default: 1)",
    )
    parser.add_argument(
        "--name",
        help="only show devices whose advertised name contains this text",
    )
    parser.add_argument(
        "--address",
        help="only show the device with this Bluetooth address (selects it automatically if unique)",
    )
    sort_group = parser.add_mutually_exclusive_group()
    sort_group.add_argument(
        "--sort-rssi",
        action="store_true",
        help="sort discovered devices by signal strength, strongest first",
    )
    sort_group.add_argument(
        "--sort-name",
        action="store_true",
        help="sort discovered devices alphabetically by name",
    )
    parser.add_argument(
        "--advertisement-details",
        action="store_true",
        help="collect advertised local name, power, service UUIDs, and data",
    )
    parser.add_argument(
        "--min-rssi",
        type=int,
        metavar="DBM",
        help="hide devices weaker than this RSSI threshold (-127 to 20 dBm)",
    )
    parser.add_argument(
        "--max-rssi",
        type=int,
        metavar="DBM",
        help="hide devices stronger than this RSSI threshold (-127 to 20 dBm)",
    )
    parser.add_argument(
        "--connect-timeout",
        type=float,
        default=15.0,
        metavar="SECONDS",
        help="connection timeout from 1 to 60 seconds (default: 15)",
    )
    parser.add_argument(
        "--service-uuid",
        help="restrict read-mode characteristic choices to this service UUID",
    )
    parser.add_argument(
        "--characteristic",
        help="select a readable characteristic by its UUID (short or canonical form)",
    )
    parser.add_argument(
        "--stop-after-unchanged",
        type=int,
        metavar="N",
        help="stop after N consecutive reads return the same value (1 to 10)",
    )
    parser.add_argument(
        "--reads",
        type=int,
        metavar="N",
        help="read count (1 to 10); prompts if omitted",
    )
    parser.add_argument(
        "--rate",
        type=float,
        metavar="RPS",
        help="read rate (>0 to 1.0 per second); prompts if omitted",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--list-only",
        action="store_true",
        help="list matching devices and exit without connecting",
    )
    mode_group.add_argument(
        "--inventory-only",
        action="store_true",
        help="connect and list GATT services/characteristics without reading values",
    )
    mode_group.add_argument(
        "--kali-check",
        action="store_true",
        help="run ten read-only Kali/Linux Bluetooth environment checks and exit",
    )
    mode_group.add_argument(
        "--uuid-info",
        metavar="UUID",
        help="resolve a Bluetooth UUID locally without scanning or connecting",
    )
    parser.add_argument(
        "--json-output",
        metavar="FILE",
        help="save scan details and read results to a JSON report",
    )
    parser.add_argument(
        "--csv-output",
        metavar="FILE",
        help="save read results as a spreadsheet-friendly CSV file",
    )
    parser.add_argument(
        "--inventory-csv-output",
        metavar="FILE",
        help="save discovered GATT inventory rows as CSV",
    )
    parser.add_argument(
        "--markdown-output",
        metavar="FILE",
        help="save a concise Markdown session summary",
    )
    args = parser.parse_args(argv)
    if not MIN_SCAN_SECONDS <= args.scan_time <= MAX_SCAN_SECONDS:
        parser.error("--scan-time must be from 1 to 30 seconds")
    if not 1 <= args.scan_attempts <= 3:
        parser.error("--scan-attempts must be from 1 to 3")
    if not math.isfinite(args.retry_delay) or not 0.2 <= args.retry_delay <= 10.0:
        parser.error("--retry-delay must be from 0.2 to 10 seconds")
    if args.reads is not None and not 1 <= args.reads <= MAX_READS:
        parser.error(f"--reads must be from 1 to {MAX_READS}")
    if args.stop_after_unchanged is not None and not 1 <= args.stop_after_unchanged <= MAX_READS:
        parser.error(f"--stop-after-unchanged must be from 1 to {MAX_READS}")
    if args.rate is not None and (
        not math.isfinite(args.rate) or not 0.0 < args.rate <= MAX_READS_PER_SECOND
    ):
        parser.error("--rate must be greater than 0 and at most 1 read per second")
    if args.min_rssi is not None and not -127 <= args.min_rssi <= 20:
        parser.error("--min-rssi must be from -127 to 20 dBm")
    if args.max_rssi is not None and not -127 <= args.max_rssi <= 20:
        parser.error("--max-rssi must be from -127 to 20 dBm")
    if args.min_rssi is not None and args.max_rssi is not None and args.min_rssi > args.max_rssi:
        parser.error("--min-rssi cannot be greater than --max-rssi")
    if not math.isfinite(args.connect_timeout) or not 1.0 <= args.connect_timeout <= 60.0:
        parser.error("--connect-timeout must be from 1 to 60 seconds")
    if (args.list_only or args.inventory_only or args.kali_check or args.uuid_info) and any(
        value is not None
        for value in (
            args.service_uuid,
            args.characteristic,
            args.reads,
            args.rate,
            args.stop_after_unchanged,
        )
    ):
        parser.error("read-mode options cannot be combined with discovery, inventory, or --kali-check modes")
    if (args.list_only or args.kali_check or args.uuid_info) and (
        args.csv_output or args.inventory_csv_output
    ):
        parser.error("CSV read/inventory exports require a GATT connection mode")
    if args.transport == "classic" and args.advertisement_details:
        parser.error("--advertisement-details applies only to BLE scans")
    return args


def ask_int(prompt, minimum, maximum):
    while True:
        try:
            value = int(input(prompt).strip())
        except ValueError:
            print("Enter a whole number.")
            continue

        if minimum <= value <= maximum:
            return value

        print(f"Enter a number from {minimum} to {maximum}.")


def ask_rate():
    while True:
        try:
            rate = float(
                input("Reads per second (allowed range: >0 to 1.0): ").strip()
            )
        except ValueError:
            print("Enter a number, such as 1 or 0.5.")
            continue

        if 0.0 < rate <= MAX_READS_PER_SECOND:
            return rate

        print(
            "Rate rejected. This tool supports at most 1 read per second; "
            "millisecond rates are not supported."
        )


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def uuid_name(identifier):
    """Return a standard Bluetooth SIG name for a UUID, if Bleak knows it."""
    try:
        name = uuidstr_to_str(normalize_uuid(identifier) or str(identifier))
    except (AttributeError, ValueError):
        return None
    return None if name == "Unknown" else name


def normalize_uuid(identifier):
    """Canonicalize full or 16/32-bit UUID spellings where possible."""
    text = str(identifier).strip().lower()
    if len(text) == 4 and all(char in "0123456789abcdef" for char in text):
        text = f"0000{text}-0000-1000-8000-00805f9b34fb"
    elif len(text) == 8 and all(char in "0123456789abcdef" for char in text):
        text = f"{text}-0000-1000-8000-00805f9b34fb"
    try:
        return str(uuid.UUID(text))
    except ValueError:
        return None


def uuids_match(first, second):
    first_normalized = normalize_uuid(first)
    second_normalized = normalize_uuid(second)
    if first_normalized is not None and second_normalized is not None:
        return first_normalized == second_normalized
    return str(first).casefold() == str(second).casefold()


def uuid_info_record(identifier):
    canonical = normalize_uuid(identifier)
    return {
        "input": str(identifier),
        "canonical_uuid": canonical,
        "standard_name": uuid_name(identifier),
        "recognized": uuid_name(identifier) is not None,
    }


def signal_quality(rssi):
    if rssi is None:
        return "unknown"
    if rssi >= -60:
        return "strong"
    if rssi >= -75:
        return "moderate"
    return "weak"


def decode_known_value(characteristic_uuid, value):
    """Decode a few well-known, fixed-format GATT values without altering bytes."""
    name = uuid_name(characteristic_uuid)
    raw = bytes(value)
    if name == "Battery Level" and len(raw) == 1 and raw[0] <= 100:
        return f"Battery level: {raw[0]}%"
    if name == "Temperature" and len(raw) == 2:
        hundredths_c = int.from_bytes(raw, byteorder="little", signed=True)
        return f"Temperature: {hundredths_c / 100:.2f} °C"
    if name == "Humidity" and len(raw) == 2:
        hundredths_percent = int.from_bytes(raw, byteorder="little", signed=False)
        if hundredths_percent <= 10000:
            return f"Humidity: {hundredths_percent / 100:.2f}% RH"
    return None


async def discover_classic_devices(scan_time):
    """Run a bounded BR/EDR inquiry through optional PyBluez; no profile connections."""
    try:
        import bluetooth
    except ImportError as exc:
        raise RuntimeError(
            "Classic discovery requires PyBluez. On Kali install python3-bluez and "
            "use a venv created with --system-site-packages."
        ) from exc

    duration = max(1, min(30, math.ceil(scan_time)))
    results = await asyncio.to_thread(
        bluetooth.discover_devices,
        duration=duration,
        lookup_names=True,
        flush_cache=True,
    )
    devices = []
    for item in results:
        address, name = item if isinstance(item, tuple) else (item, None)
        devices.append(
            SimpleNamespace(
                name=name,
                address=address,
                rssi=None,
                transport="classic",
            )
        )
    return devices


def advertisement_record(advertisement):
    if advertisement is None:
        return None
    record = {
        "local_name": getattr(advertisement, "local_name", None),
        "service_uuids": list(getattr(advertisement, "service_uuids", []) or []),
        "manufacturer_data": [
            {"company_id": company_id, "data_hex": bytes(data).hex(" ")}
            for company_id, data in getattr(advertisement, "manufacturer_data", {}).items()
        ],
        "service_data": [
            {"uuid": uuid, "data_hex": bytes(data).hex(" ")}
            for uuid, data in getattr(advertisement, "service_data", {}).items()
        ],
    }
    for key, attr in (("rssi_dbm", "rssi"), ("tx_power_dbm", "tx_power")):
        value = getattr(advertisement, attr, None)
        if value is not None:
            record[key] = value
    return record


def device_rssi(device, advertisement=None):
    rssi = getattr(device, "rssi", None)
    if rssi is None:
        rssi = getattr(advertisement, "rssi", None)
    return rssi


def device_record(device, advertisement=None):
    adv = advertisement_record(advertisement)
    record = {
        "name": getattr(device, "name", None) or (adv or {}).get("local_name"),
        "address": getattr(device, "address", None),
        "transport": getattr(device, "transport", "ble"),
    }
    rssi = device_rssi(device, advertisement)
    if rssi is not None:
        record["rssi_dbm"] = rssi
    if adv is not None:
        record["advertisement"] = adv
    return record


def device_matches(
    device, name_filter, address_filter, min_rssi=None, advertisement=None, max_rssi=None
):
    adv = advertisement_record(advertisement)
    name = getattr(device, "name", None) or (adv or {}).get("local_name") or ""
    address = getattr(device, "address", "") or ""
    rssi = device_rssi(device, advertisement)
    if name_filter and name_filter.casefold() not in name.casefold():
        return False
    if address_filter and address_filter.casefold() != address.casefold():
        return False
    if min_rssi is not None and (rssi is None or rssi < min_rssi):
        return False
    if max_rssi is not None and (rssi is None or rssi > max_rssi):
        return False
    return True


def save_json_report(path, report):
    try:
        output_path = Path(path).expanduser()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"JSON report saved to {output_path}")
    except (OSError, TypeError, ValueError) as exc:
        print(f"Could not save JSON report: {exc}")


def save_csv_report(path, report):
    columns = [
        "timestamp",
        "device_name",
        "device_address",
        "service_uuid",
        "service_name",
        "characteristic_uuid",
        "characteristic_name",
        "read_number",
        "hex",
        "utf8",
        "decoded",
        "changed_from_previous",
        "elapsed_ms",
        "status",
        "error",
    ]
    device = report.get("selected_device") or {}
    characteristic = report.get("selected_characteristic") or {}
    try:
        output_path = Path(path).expanduser()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", newline="", encoding="utf-8") as output_file:
            writer = csv.DictWriter(output_file, fieldnames=columns)
            writer.writeheader()
            for read in report.get("reads", []):
                writer.writerow(
                    {
                        **read,
                        "device_name": device.get("name"),
                        "device_address": device.get("address"),
                        "service_uuid": characteristic.get("service_uuid"),
                        "service_name": characteristic.get("service_name"),
                        "characteristic_uuid": characteristic.get("uuid"),
                        "characteristic_name": characteristic.get("name"),
                        "status": report.get("status"),
                        "error": report.get("error"),
                    }
                )
            if not report.get("reads"):
                writer.writerow(
                    {
                        "device_name": device.get("name"),
                        "device_address": device.get("address"),
                        "service_uuid": characteristic.get("service_uuid"),
                        "service_name": characteristic.get("service_name"),
                        "characteristic_uuid": characteristic.get("uuid"),
                        "characteristic_name": characteristic.get("name"),
                        "status": report.get("status"),
                        "error": report.get("error"),
                    }
                )
        print(f"CSV report saved to {output_path}")
    except (OSError, ValueError) as exc:
        print(f"Could not save CSV report: {exc}")


def save_inventory_csv(path, report):
    columns = [
        "service_uuid",
        "service_name",
        "characteristic_uuid",
        "characteristic_name",
        "handle",
        "properties",
        "readable",
        "descriptors",
    ]
    try:
        output_path = Path(path).expanduser()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", newline="", encoding="utf-8") as output_file:
            writer = csv.DictWriter(output_file, fieldnames=columns)
            writer.writeheader()
            for service in report.get("gatt_inventory", []):
                for characteristic in service["characteristics"]:
                    writer.writerow(
                        {
                            "service_uuid": service["uuid"],
                            "service_name": service.get("name"),
                            "characteristic_uuid": characteristic["uuid"],
                            "characteristic_name": characteristic.get("name"),
                            "handle": characteristic.get("handle"),
                            "properties": ", ".join(characteristic["properties"]),
                            "readable": characteristic["readable"],
                            "descriptors": ", ".join(
                                descriptor["uuid"]
                                for descriptor in characteristic["descriptors"]
                            ),
                        }
                    )
        print(f"GATT inventory CSV saved to {output_path}")
    except (OSError, ValueError) as exc:
        print(f"Could not save inventory CSV: {exc}")


def save_markdown_report(path, report):
    def cell(value):
        return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")

    def table(headers, rows):
        lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
        lines.extend("| " + " | ".join(cell(item) for item in row) + " |" for row in rows)
        return lines

    started = report.get("started_at")
    finished = report.get("finished_at")
    duration = None
    if started and finished:
        try:
            duration = (
                datetime.fromisoformat(finished) - datetime.fromisoformat(started)
            ).total_seconds()
        except ValueError:
            pass

    lines = [
        "# BLE Inspector Session Report",
        "",
        "## 1. Session metadata",
        f"- **Status:** {report.get('status', 'unknown')}",
        f"- **Started:** {started or 'unknown'}",
        f"- **Finished:** {finished or 'unknown'}",
        f"- **Duration:** {duration:.2f} seconds" if duration is not None else "- **Duration:** unavailable",
        f"- **Version:** {APP_VERSION}",
        "",
        "## 2. Run configuration",
        "```json",
        json.dumps(
            {
                "transport": report.get("transport", "ble"),
                "scan_time_seconds": report.get("scan_time_seconds"),
                "scan_attempts_requested": report.get("scan_attempts_requested"),
                "retry_delay_seconds": report.get("retry_delay_seconds"),
                "filters": report.get("filters", {}),
                "connect_timeout_seconds": report.get("connect_timeout_seconds"),
                "service_uuid_filter": report.get("service_uuid_filter"),
                "requested_characteristic_uuid": report.get("requested_characteristic_uuid"),
                "requested_reads": report.get("requested_reads"),
                "requested_reads_per_second": report.get("requested_reads_per_second"),
                "stop_after_unchanged": report.get("stop_after_unchanged"),
            },
            indent=2,
        ),
        "```",
        "",
        "## 3. Scan attempts",
    ]

    attempts = report.get("scan_attempts", [])
    if attempts:
        lines.extend(
            table(
                ["Attempt", "Status", "Discovered", "Matched", "Error"],
                [
                    [a.get("attempt"), a.get("status"), a.get("discovered_count"),
                     a.get("matching_count"), a.get("error")]
                    for a in attempts
                ],
            )
        )
    else:
        lines.append("No scan attempts were made.")

    lines.extend(["", "## 4. Scan summary"])
    if report.get("scan_summary"):
        lines.extend(["```json", json.dumps(report["scan_summary"], indent=2), "```"])
    else:
        lines.append("No scan summary available.")

    lines.extend(["", "## 5. Discovered devices"])
    devices = report.get("devices", [])
    if devices:
        lines.extend(
            table(
                ["Transport", "Name", "Address", "RSSI dBm", "Signal", "Advertised services", "Manufacturer IDs"],
                [
                    [
                        item.get("transport"), item.get("name"), item.get("address"), item.get("rssi_dbm"),
                        signal_quality(item.get("rssi_dbm")),
                        len((item.get("advertisement") or {}).get("service_uuids", [])),
                        ", ".join(
                            str(record.get("company_id"))
                            for record in (item.get("advertisement") or {}).get("manufacturer_data", [])
                        ),
                    ]
                    for item in devices
                ],
            )
        )
    else:
        lines.append("No matching devices recorded.")

    lines.extend(["", "## 6. Selected device and advertisement"])
    selected = report.get("selected_device") or {}
    if selected:
        lines.extend(
            [
                f"- **Transport:** {selected.get('transport', 'ble')}",
                f"- **Name:** {selected.get('name') or '(unknown)'}",
                f"- **Address:** {selected.get('address')}",
            ]
        )
        advertisement = selected.get("advertisement") or {}
        if advertisement:
            lines.extend(["", "Advertisement details:", "```json", json.dumps(advertisement, indent=2), "```"])
    else:
        lines.append("No device was selected.")

    lines.extend(["", "## 7. GATT inventory"])
    if report.get("gatt_summary"):
        lines.extend(["```json", json.dumps(report["gatt_summary"], indent=2), "```"])
    inventory_rows = []
    for service in report.get("gatt_inventory", []):
        for characteristic in service.get("characteristics", []):
            inventory_rows.append(
                [
                    service.get("uuid"), service.get("name"), characteristic.get("uuid"),
                    characteristic.get("name"), characteristic.get("handle"),
                    ", ".join(characteristic.get("properties", [])),
                    "yes" if characteristic.get("readable") else "no",
                    ", ".join(d.get("uuid", "") for d in characteristic.get("descriptors", [])),
                ]
            )
    if inventory_rows:
        lines.extend(
            table(
                ["Service UUID", "Service", "Characteristic UUID", "Characteristic", "Handle", "Properties", "Readable", "Descriptors"],
                inventory_rows,
            )
        )
    elif not report.get("gatt_summary"):
        lines.append("No GATT inventory recorded.")

    lines.extend(["", "## 8. Selected characteristic"])
    selected_characteristic = report.get("selected_characteristic") or {}
    if selected_characteristic:
        lines.extend(
            [
                f"- **UUID:** {selected_characteristic.get('uuid')} ({selected_characteristic.get('name') or 'unknown'})",
                f"- **Service:** {selected_characteristic.get('service_uuid')} ({selected_characteristic.get('service_name') or 'unknown'})",
                f"- **Properties:** {', '.join(selected_characteristic.get('properties', []))}",
            ]
        )
    else:
        lines.append("No characteristic was selected.")

    lines.extend(["", "## 9. Read analytics and values"])
    if report.get("read_summary"):
        lines.extend(["```json", json.dumps(report["read_summary"], indent=2), "```"])
    reads = report.get("reads", [])
    if reads:
        lines.extend(
            table(
                ["#", "Timestamp", "Hex", "Text / decoded", "Latency ms", "Changed"],
                [
                    [r.get("read_number"), r.get("timestamp"), f"`{r.get('hex', '')}`",
                     r.get("decoded") or r.get("utf8"), r.get("elapsed_ms"),
                     r.get("changed_from_previous")]
                    for r in reads
                ],
            )
        )
    else:
        lines.append("No characteristic reads recorded.")

    lines.extend(["", "## 10. Kali/Linux preflight"])
    checks = report.get("kali_preflight", [])
    if checks:
        lines.extend(
            table(
                ["Check", "Status", "Detail"],
                [[c.get("name"), c.get("status"), c.get("detail")] for c in checks],
            )
        )
    else:
        lines.append("Preflight checks were not run in this session.")

    warnings = [c for c in checks if c.get("status") in {"WARN", "FAIL"}]
    if warnings:
        lines.extend(["", "### Suggested follow-up"])
        lines.extend(f"- {cell(item.get('name'))}: {cell(item.get('detail'))}" for item in warnings)
    if report.get("error"):
        lines.extend(["", "## Error", cell(report["error"])])

    try:
        output_path = Path(path).expanduser()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"Markdown report saved to {output_path}")
    except OSError as exc:
        print(f"Could not save Markdown report: {exc}")


async def inspect(args, report):
    scan_history = []
    successful_scan = False
    discovered = []
    advertisements = {}
    devices = []

    for attempt in range(1, args.scan_attempts + 1):
        print(
            f"\nScanning for {args.scan_time:g} seconds "
            f"(attempt {attempt}/{args.scan_attempts})..."
        )
        discovered = []
        advertisements = {}
        errors = []
        successful_transports = []

        if args.transport in {"ble", "both"}:
            try:
                if args.advertisement_details:
                    discovered_data = await BleakScanner.discover(
                        timeout=args.scan_time, return_adv=True
                    )
                    scan_results = list(discovered_data.values())
                    advertisements = {device.address: adv for device, adv in scan_results}
                    discovered.extend(device for device, _ in scan_results)
                else:
                    discovered.extend(
                        await BleakScanner.discover(timeout=args.scan_time)
                    )
                successful_transports.append("ble")
            except Exception as exc:
                errors.append({"transport": "ble", "error": str(exc)})
                print(f"BLE scan failed: {exc}")

        if args.transport in {"classic", "both"}:
            try:
                classic_devices = await discover_classic_devices(args.scan_time)
                discovered.extend(classic_devices)
                successful_transports.append("classic")
            except Exception as exc:
                errors.append({"transport": "classic", "error": str(exc)})
                print(f"Classic discovery failed: {exc}")

        if successful_transports:
            successful_scan = True
            devices = [
                device
                for device in discovered
                if device_matches(
                    device,
                    args.name,
                    args.address,
                    args.min_rssi,
                    advertisements.get(getattr(device, "address", None)),
                    args.max_rssi,
                )
            ]
            scan_history.append(
                {
                    "attempt": attempt,
                    "status": "completed_with_warnings" if errors else "completed",
                    "transports": successful_transports,
                    "discovered_count": len(discovered),
                    "matching_count": len(devices),
                    "errors": errors,
                }
            )
            if errors:
                for error in errors:
                    report.setdefault("warnings", []).append(error)
            if devices:
                break
        else:
            scan_history.append(
                {
                    "attempt": attempt,
                    "status": "error",
                    "errors": errors,
                }
            )

        if attempt < args.scan_attempts:
            print(f"No matching devices yet; retrying in {args.retry_delay:g} seconds...")
            await asyncio.sleep(args.retry_delay)

    report["scan_attempts"] = scan_history
    if not successful_scan:
        report["error"] = "All BLE scan attempts failed."
        report["status"] = "scan_error"
        return

    if args.sort_name:
        devices.sort(key=lambda device: (getattr(device, "name", None) or "").casefold())
    if args.sort_rssi:
        devices.sort(
            key=lambda device: (
                device_rssi(
                    device, advertisements.get(getattr(device, "address", None))
                ) is None,
                -(
                    device_rssi(
                        device, advertisements.get(getattr(device, "address", None))
                    )
                    or 0
                ),
            )
        )
    report["devices"] = [
        device_record(device, advertisements.get(getattr(device, "address", None)))
        for device in devices
    ]
    report["scan_summary"] = {
        "attempts_made": len(scan_history),
        "total_observations_across_attempts": sum(
            item.get("discovered_count", 0) for item in scan_history
        ),
        "discovered_count": len(discovered),
        "matching_count": len(devices),
        "filtered_out_count": len(discovered) - len(devices),
        "matching_by_transport": {
            transport: sum(
                getattr(device, "transport", "ble") == transport
                for device in devices
            )
            for transport in ("ble", "classic")
        },
    }

    print(
        "Scan summary: "
        f"{report['scan_summary']['discovered_count']} discovered, "
        f"{report['scan_summary']['matching_count']} matched, "
        f"{report['scan_summary']['filtered_out_count']} filtered out."
    )
    if not devices:
        print("No matching BLE devices found.")
        report["status"] = "no_matching_devices"
        return

    print("\nNearby BLE devices:")
    for number, device in enumerate(devices, start=1):
        details = device_record(
            device, advertisements.get(getattr(device, "address", None))
        )
        name = details["name"] or "(unknown name)"
        rssi = (
            f" | RSSI: {details['rssi_dbm']} dBm ({signal_quality(details['rssi_dbm'])})"
            if "rssi_dbm" in details
            else " | RSSI: unknown"
        )
        transport = details.get("transport", "ble").upper()
        print(f"{number}. [{transport}] {name} — {details['address']}{rssi}")
        adv = details.get("advertisement")
        if adv:
            print(
                "   Advertisement: "
                f"services={len(adv['service_uuids'])}, "
                f"manufacturer IDs={[item['company_id'] for item in adv['manufacturer_data']]}, "
                f"tx power={adv.get('tx_power_dbm', 'unknown')} dBm"
            )

    if args.list_only:
        print("List-only mode: no connection was made.")
        report["status"] = "listed"
        return

    if args.address and len(devices) == 1:
        selected_device = devices[0]
        print("\nUsing the uniquely matched --address device.")
    else:
        device_number = ask_int("\nSelect a device number: ", 1, len(devices))
        selected_device = devices[device_number - 1]
    selected_advertisement = advertisements.get(
        getattr(selected_device, "address", None)
    )
    report["selected_device"] = device_record(selected_device, selected_advertisement)
    if getattr(selected_device, "transport", "ble") == "classic":
        print(
            "Classic BR/EDR devices are discovery-only in this utility; "
            "GATT inventory and characteristic reads are available for BLE devices only."
        )
        report["status"] = "classic_discovery_only"
        return

    confirm_name = (
        getattr(selected_device, "name", None)
        or getattr(selected_advertisement, "local_name", None)
        or selected_device.address
    )
    confirm = input(
        f"Connect to {confirm_name}? [y/N]: "
    ).strip().lower()
    if confirm != "y":
        print("Cancelled.")
        report["status"] = "cancelled"
        return

    try:
        async with BleakClient(
            selected_device, timeout=args.connect_timeout
        ) as client:
            print("\nConnected. Inspecting GATT services and characteristics...")
            readable_characteristics = []
            inventory = []
            for service in client.services:
                service_record = {
                    "uuid": service.uuid,
                    "name": uuid_name(service.uuid),
                    "characteristics": [],
                }
                for characteristic in service.characteristics:
                    properties = list(characteristic.properties)
                    descriptors = [
                        {
                            "uuid": descriptor.uuid,
                            "name": uuid_name(descriptor.uuid),
                            "handle": getattr(descriptor, "handle", None),
                        }
                        for descriptor in getattr(characteristic, "descriptors", [])
                    ]
                    characteristic_record = {
                        "uuid": characteristic.uuid,
                        "name": uuid_name(characteristic.uuid),
                        "handle": getattr(characteristic, "handle", None),
                        "properties": properties,
                        "readable": "read" in properties,
                        "descriptors": descriptors,
                    }
                    service_record["characteristics"].append(characteristic_record)
                    if "read" in properties:
                        readable_characteristics.append((service, characteristic))
                inventory.append(service_record)
            report["gatt_inventory"] = inventory
            all_characteristics = [
                characteristic
                for service in inventory
                for characteristic in service["characteristics"]
            ]
            report["gatt_summary"] = {
                "service_count": len(inventory),
                "characteristic_count": len(all_characteristics),
                "readable_characteristic_count": sum(
                    item["readable"] for item in all_characteristics
                ),
                "descriptor_count": sum(
                    len(item["descriptors"]) for item in all_characteristics
                ),
            }

            if args.inventory_only:
                summary = report["gatt_summary"]
                print(
                    "GATT summary: "
                    f"{summary['service_count']} services, "
                    f"{summary['characteristic_count']} characteristics, "
                    f"{summary['readable_characteristic_count']} readable, "
                    f"{summary['descriptor_count']} descriptors"
                )
                for service in inventory:
                    service_name = f" ({service['name']})" if service["name"] else ""
                    print(f"\nService: {service['uuid']}{service_name}")
                    for characteristic in service["characteristics"]:
                        properties = ", ".join(characteristic["properties"]) or "none"
                        char_name = (
                            f" ({characteristic['name']})" if characteristic["name"] else ""
                        )
                        print(
                            f"  Characteristic: {characteristic['uuid']}{char_name} "
                            f"| Properties: {properties} "
                            f"| Readable: {'yes' if characteristic['readable'] else 'no'}"
                        )
                        for descriptor in characteristic["descriptors"]:
                            descriptor_name = (
                                f" ({descriptor['name']})" if descriptor["name"] else ""
                            )
                            print(f"    Descriptor: {descriptor['uuid']}{descriptor_name}")
                report["status"] = "inventory_completed"
                print("\nInventory complete; no characteristic values were read.")
                return

            if args.service_uuid:
                readable_characteristics = [
                    item
                    for item in readable_characteristics
                    if uuids_match(item[0].uuid, args.service_uuid)
                ]

            if not readable_characteristics:
                if args.service_uuid:
                    print("No readable characteristics matched that service UUID.")
                    report["status"] = "no_characteristics_for_service"
                else:
                    print("No readable characteristics were found.")
                    report["status"] = "no_readable_characteristics"
                return

            print("\nReadable characteristics:")
            for number, (service, characteristic) in enumerate(
                readable_characteristics, start=1
            ):
                properties = ", ".join(characteristic.properties)
                characteristic_name = uuid_name(characteristic.uuid)
                service_name = uuid_name(service.uuid)
                char_label = f" ({characteristic_name})" if characteristic_name else ""
                service_label = f" ({service_name})" if service_name else ""
                handle = getattr(characteristic, "handle", None)
                handle_label = f" | Handle: {handle}" if handle is not None else ""
                print(
                    f"{number}. Characteristic: {characteristic.uuid}{char_label} "
                    f"| Service: {service.uuid}{service_label} "
                    f"| Properties: {properties}{handle_label}"
                )

            if args.characteristic:
                matches = [
                    item
                    for item in readable_characteristics
                    if uuids_match(item[1].uuid, args.characteristic)
                ]
                if not matches:
                    print("No readable characteristic matched that UUID.")
                    report["status"] = "characteristic_not_found"
                    return
                if len(matches) == 1:
                    selected_service, selected_characteristic = matches[0]
                else:
                    print("That UUID appears more than once; choose the service instance:")
                    for number, (service, characteristic) in enumerate(matches, start=1):
                        print(f"{number}. Service: {service.uuid} | Characteristic: {characteristic.uuid}")
                    characteristic_number = ask_int("Select an instance: ", 1, len(matches))
                    selected_service, selected_characteristic = matches[
                        characteristic_number - 1
                    ]
            else:
                characteristic_number = ask_int(
                    "\nSelect a characteristic number: ", 1, len(readable_characteristics)
                )
                selected_service, selected_characteristic = readable_characteristics[
                    characteristic_number - 1
                ]
            report["selected_characteristic"] = {
                "uuid": selected_characteristic.uuid,
                "name": uuid_name(selected_characteristic.uuid),
                "service_uuid": selected_service.uuid,
                "service_name": uuid_name(selected_service.uuid),
                "properties": list(selected_characteristic.properties),
            }

            count = args.reads or ask_int(
                f"Number of reads (1-{MAX_READS}): ", 1, MAX_READS
            )
            rate = args.rate if args.rate is not None else ask_rate()
            report["requested_reads"] = count
            report["requested_reads_per_second"] = rate

            print("\nStarting read-only requests...")
            next_allowed_time = time.monotonic()
            previous_value = None
            consecutive_unchanged = 0
            changed_count = 0
            unchanged_count = 0
            stopped_early = False
            read_failed = False
            for number in range(1, count + 1):
                delay = next_allowed_time - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
                request_start = time.monotonic()
                try:
                    value = await client.read_gatt_char(selected_characteristic)
                except Exception as exc:
                    error = f"Read failed: {exc}"
                    report["error"] = error
                    read_failed = True
                    print(error)
                    break

                read_completed = time.monotonic()
                raw = bytes(value)
                changed = None if previous_value is None else raw != previous_value
                entry = {
                    "read_number": number,
                    "timestamp": utc_now(),
                    "hex": raw.hex(" "),
                    "changed_from_previous": changed,
                    "elapsed_ms": round((read_completed - request_start) * 1000, 3),
                }
                try:
                    text_value = raw.decode("utf-8")
                    if text_value.isprintable():
                        entry["utf8"] = text_value
                except UnicodeDecodeError:
                    pass
                decoded_value = decode_known_value(
                    selected_characteristic.uuid, raw
                )
                if decoded_value:
                    entry["decoded"] = decoded_value
                report["reads"].append(entry)
                print(
                    f"Read {number}/{count} ({entry['elapsed_ms']:.3f} ms): "
                    f"{entry['hex'] or '(empty)'}"
                )
                if "utf8" in entry and entry["utf8"]:
                    print(f"  UTF-8: {entry['utf8']}")
                if "decoded" in entry:
                    print(f"  {entry['decoded']}")
                if changed is not None:
                    print(f"  Changed since previous read: {'yes' if changed else 'no'}")
                    if changed:
                        changed_count += 1
                        consecutive_unchanged = 0
                    else:
                        unchanged_count += 1
                        consecutive_unchanged += 1
                previous_value = raw
                next_allowed_time = request_start + (1.0 / rate)
                if (
                    args.stop_after_unchanged is not None
                    and consecutive_unchanged >= args.stop_after_unchanged
                ):
                    print(
                        "Stopping early after "
                        f"{consecutive_unchanged} consecutive unchanged reads."
                    )
                    stopped_early = True
                    break

            latencies = [read["elapsed_ms"] for read in report["reads"]]
            report["read_summary"] = {
                "successful_reads": len(report["reads"]),
                "changed_reads": changed_count,
                "unchanged_reads": unchanged_count,
                "latency_ms": {
                    "minimum": min(latencies) if latencies else None,
                    "average": round(sum(latencies) / len(latencies), 3) if latencies else None,
                    "maximum": max(latencies) if latencies else None,
                },
            }
            print(
                "Read summary: "
                f"{report['read_summary']['successful_reads']} successful, "
                f"{changed_count} changed, {unchanged_count} unchanged."
            )
            if read_failed:
                report["status"] = "read_error"
            elif stopped_early:
                report["status"] = "stopped_after_unchanged"
            else:
                report["status"] = "completed"
            print("Finished.")
    except Exception as exc:
        report["error"] = f"Connection or BLE operation failed: {exc}"
        report["status"] = "error"
        print(report["error"])


def _run_command(*command):
    """Run a bounded, read-only system diagnostic command without a shell."""
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=4,
        )
        return result.returncode, result.stdout.strip(), result.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, "", str(exc)


def run_kali_preflight():
    """Run ten non-mutating Kali/Linux and Bluetooth readiness checks."""
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    release = {}
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                release[key] = value.strip().strip('"')
    except OSError:
        pass
    distro = release.get("PRETTY_NAME", platform.platform())
    if "kali" in (release.get("ID", "") + release.get("ID_LIKE", "")).casefold():
        add("Kali Linux detected", "PASS", distro)
    elif platform.system() == "Linux":
        add("Kali/Linux platform", "WARN", f"Running on {distro}; Kali-specific environment not detected")
    else:
        add("Kali/Linux platform", "FAIL", f"Unsupported platform: {platform.system()}")

    py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    add(
        "Python runtime",
        "PASS" if sys.version_info >= (3, 10) else "FAIL",
        f"Python {py}" + (" (3.10+ recommended)" if sys.version_info < (3, 10) else ""),
    )

    try:
        bleak_version = importlib.metadata.version("bleak")
        add("Bleak installation", "PASS", f"Bleak {bleak_version}")
    except importlib.metadata.PackageNotFoundError:
        add("Bleak installation", "FAIL", "Install with: python -m pip install bleak")

    if sys.prefix != sys.base_prefix:
        add("Virtual environment", "PASS", sys.prefix)
    else:
        add("Virtual environment", "WARN", "No venv detected; use a project virtual environment")

    bluetoothctl = shutil.which("bluetoothctl")
    add(
        "BlueZ bluetoothctl command",
        "PASS" if bluetoothctl else "FAIL",
        bluetoothctl or "Not found; install BlueZ (sudo apt install bluez)",
    )

    systemctl = shutil.which("systemctl")
    if not systemctl:
        add("Bluetooth service", "SKIP", "systemctl unavailable")
    else:
        code, stdout, stderr = _run_command(systemctl, "is-active", "bluetooth")
        state = stdout or stderr or "no status returned"
        add("Bluetooth service", "PASS" if code == 0 and stdout == "active" else "WARN", state)

    if not bluetoothctl:
        add("Bluetooth adapter discovery", "SKIP", "bluetoothctl unavailable")
        add("Default adapter power", "SKIP", "bluetoothctl unavailable")
    else:
        code, stdout, stderr = _run_command(bluetoothctl, "list")
        found = code == 0 and "controller " in stdout.casefold()
        add(
            "Bluetooth adapter discovery",
            "PASS" if found else "WARN",
            stdout or stderr or "No controller listed; check that an adapter is connected",
        )
        code, stdout, stderr = _run_command(bluetoothctl, "show")
        powered_line = next(
            (line.strip() for line in stdout.splitlines() if line.strip().casefold().startswith("powered:")),
            None,
        )
        powered = powered_line and powered_line.casefold().endswith("yes")
        add(
            "Default adapter power",
            "PASS" if powered else "WARN",
            powered_line or stderr or "No powered-state reported; run bluetoothctl show to inspect",
        )

    rfkill = shutil.which("rfkill")
    if not rfkill:
        add("Radio block status", "SKIP", "rfkill command unavailable")
    else:
        code, stdout, stderr = _run_command(rfkill, "list", "bluetooth")
        blocked = any(
            line.strip().casefold().endswith("yes")
            for line in stdout.splitlines()
            if "blocked:" in line.casefold()
        )
        if blocked:
            add("Radio block status", "WARN", "Bluetooth is blocked; inspect with rfkill list bluetooth")
        elif code == 0:
            add("Radio block status", "PASS", "No Bluetooth block reported")
        else:
            add("Radio block status", "WARN", stdout or stderr or "Could not determine rfkill state")

    bus_socket = Path("/run/dbus/system_bus_socket")
    bus_ready = bus_socket.exists() and os.access(bus_socket, os.R_OK | os.W_OK)
    add(
        "System D-Bus access",
        "PASS" if bus_ready else "WARN",
        "System bus socket exists and is accessible" if bus_ready else "System bus socket missing or inaccessible",
    )
    return checks


def print_preflight(checks):
    for check in checks:
        print(f"[{check['status']:<4}] {check['name']}: {check['detail']}")
    statuses = {check["status"] for check in checks}
    if "FAIL" in statuses:
        overall = "FAIL"
    elif "WARN" in statuses:
        overall = "WARN"
    else:
        overall = "PASS"
    print(f"Kali preflight result: {overall} ({len(checks)} checks)")
    return overall


async def main(argv=None):
    print_banner()
    args = parse_args(argv)
    report = {
        "tool": "BLE GATT Read-Only Inspector",
        "started_at": utc_now(),
        "transport": args.transport,
        "scan_time_seconds": args.scan_time,
        "scan_attempts_requested": args.scan_attempts,
        "retry_delay_seconds": args.retry_delay,
        "filters": {
            "name": args.name,
            "address": args.address,
            "sort_rssi": args.sort_rssi,
            "sort_name": args.sort_name,
            "min_rssi_dbm": args.min_rssi,
            "max_rssi_dbm": args.max_rssi,
            "advertisement_details": args.advertisement_details,
        },
        "connect_timeout_seconds": args.connect_timeout,
        "requested_characteristic_uuid": args.characteristic,
        "service_uuid_filter": args.service_uuid,
        "stop_after_unchanged": args.stop_after_unchanged,
        "devices": [],
        "reads": [],
    }
    preflight_result = None
    try:
        if args.kali_check:
            checks = run_kali_preflight()
            report["kali_preflight"] = checks
            preflight_result = print_preflight(checks)
            report["status"] = preflight_result.casefold()
        elif args.uuid_info:
            info = uuid_info_record(args.uuid_info)
            report["uuid_info"] = info
            report["status"] = "uuid_resolved" if info["canonical_uuid"] else "invalid_uuid"
            print(f"Input UUID: {info['input']}")
            print(f"Canonical UUID: {info['canonical_uuid'] or 'unrecognized format'}")
            print(f"Standard name: {info['standard_name'] or 'Unknown'}")
        else:
            await inspect(args, report)
    finally:
        report["finished_at"] = utc_now()
        if args.json_output:
            save_json_report(args.json_output, report)
        if args.csv_output:
            save_csv_report(args.csv_output, report)
        if args.inventory_csv_output:
            save_inventory_csv(args.inventory_csv_output, report)
        if args.markdown_output:
            save_markdown_report(args.markdown_output, report)
    return 1 if preflight_result == "FAIL" else 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        print("\nCancelled.")
