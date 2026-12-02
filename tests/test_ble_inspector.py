import asyncio
import builtins
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import ble_inspector


class CliFeatureTests(unittest.TestCase):
    def test_kali_preflight_runs_ten_read_only_checks(self):
        def fake_command(*command):
            if command[-2:] == ("is-active", "bluetooth"):
                return 0, "active", ""
            if command[-1:] == ("list",):
                return 0, "Controller AA:BB:CC:DD:EE:FF Kali Adapter", ""
            if command[-1:] == ("show",):
                return 0, "Powered: yes", ""
            if command[-2:] == ("list", "bluetooth"):
                return 0, "Bluetooth\n\\tSoft blocked: no\n\\tHard blocked: no", ""
            return 1, "", "unexpected command"

        with (
            patch.object(ble_inspector.shutil, "which", return_value="/usr/bin/mock"),
            patch.object(ble_inspector, "_run_command", side_effect=fake_command),
        ):
            checks = ble_inspector.run_kali_preflight()

        self.assertEqual(len(checks), 10)
        self.assertEqual(len({check["name"] for check in checks}), 10)
        self.assertTrue(all(check["status"] in {"PASS", "WARN", "FAIL", "SKIP"} for check in checks))

    def test_scan_and_read_cli_limits(self):
        args = ble_inspector.parse_args(
            ["--scan-time", "30", "--reads", "10", "--rate", "1"]
        )
        self.assertEqual((args.scan_time, args.reads, args.rate), (30, 10, 1))
        for invalid in (
            ["--scan-time", "30.1"],
            ["--reads", "11"],
            ["--rate", "1000"],
            ["--rate", "nan"],
            ["--min-rssi", "-128"],
            ["--connect-timeout", "61"],
            ["--scan-attempts", "4"],
            ["--retry-delay", "11"],
            ["--max-rssi", "21"],
            ["--min-rssi", "-60", "--max-rssi", "-80"],
            ["--stop-after-unchanged", "11"],
            ["--inventory-only", "--reads", "1"],
            ["--list-only", "--service-uuid", "180f"],
            ["--kali-check", "--rate", "1"],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(SystemExit):
                with redirect_stderr(io.StringIO()):
                    ble_inspector.parse_args(invalid)

    def test_read_limits_reject_over_limit_and_millisecond_rates(self):
        with patch.object(builtins, "input", side_effect=["11", "10"]):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ble_inspector.ask_int("reads: ", 1, 10), 10)
        with patch.object(builtins, "input", side_effect=["1000", "0.5"]):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ble_inspector.ask_rate(), 0.5)

    def test_known_bluetooth_uuids_have_human_names(self):
        self.assertEqual(
            ble_inspector.uuid_name("00002a19-0000-1000-8000-00805f9b34fb"),
            "Battery Level",
        )
        self.assertIsNone(ble_inspector.uuid_name("ffffffff-ffff-ffff-ffff-ffffffffffff"))

    def test_short_and_canonical_uuids_match(self):
        self.assertTrue(
            ble_inspector.uuids_match(
                "00002a19-0000-1000-8000-00805f9b34fb", "2A19"
            )
        )
        self.assertTrue(ble_inspector.uuids_match("180f", "0000180f-0000-1000-8000-00805f9b34fb"))
        self.assertFalse(ble_inspector.uuids_match("2a19", "2a6e"))
        info = ble_inspector.uuid_info_record("2a19")
        self.assertEqual(info["canonical_uuid"], "00002a19-0000-1000-8000-00805f9b34fb")
        self.assertEqual(info["standard_name"], "Battery Level")

    def test_signal_quality_bands(self):
        self.assertEqual(ble_inspector.signal_quality(-55), "strong")
        self.assertEqual(ble_inspector.signal_quality(-70), "moderate")
        self.assertEqual(ble_inspector.signal_quality(-90), "weak")
        self.assertEqual(ble_inspector.signal_quality(None), "unknown")

    def test_known_gatt_sensor_values_are_decoded_read_only(self):
        battery = "00002a19-0000-1000-8000-00805f9b34fb"
        temperature = "00002a6e-0000-1000-8000-00805f9b34fb"
        humidity = "00002a6f-0000-1000-8000-00805f9b34fb"
        self.assertEqual(ble_inspector.decode_known_value(battery, b"\x52"), "Battery level: 82%")
        self.assertEqual(
            ble_inspector.decode_known_value(temperature, b"\x0c\xfe"),
            "Temperature: -5.00 °C",
        )
        self.assertEqual(
            ble_inspector.decode_known_value(humidity, b"\xdf\x11"),
            "Humidity: 45.75% RH",
        )
        self.assertIsNone(ble_inspector.decode_known_value(battery, b"\x78"))

    def test_device_name_and_address_filters(self):
        device = SimpleNamespace(name="Heart Rate Sensor", address="AA:BB", rssi=-60)
        self.assertTrue(ble_inspector.device_matches(device, "heart", "aa:bb"))
        self.assertFalse(ble_inspector.device_matches(device, "battery", None))
        self.assertFalse(ble_inspector.device_matches(device, None, "CC:DD"))
        self.assertTrue(ble_inspector.device_matches(device, None, None, min_rssi=-70))
        self.assertTrue(ble_inspector.device_matches(device, None, None, max_rssi=-50))
        self.assertFalse(ble_inspector.device_matches(device, None, None, max_rssi=-70))
        weak = SimpleNamespace(name="Weak", address="11", rssi=-90)
        no_signal = SimpleNamespace(name="Unknown", address="22")
        self.assertFalse(ble_inspector.device_matches(weak, None, None, min_rssi=-70))
        self.assertFalse(ble_inspector.device_matches(no_signal, None, None, min_rssi=-70))

    def test_csv_report_exports_read_values(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            destination = Path(temp_dir) / "reports" / "reads.csv"
            report = {
                "status": "completed",
                "selected_device": {"name": "Sensor", "address": "AA:BB"},
                "selected_characteristic": {
                    "service_uuid": "service",
                    "uuid": "characteristic",
                },
                "reads": [
                    {
                        "timestamp": "2026-12-02T00:00:00+00:00",
                        "read_number": 1,
                        "hex": "41",
                        "utf8": "A",
                        "changed_from_previous": None,
                        "elapsed_ms": 2.5,
                    }
                ],
            }
            with redirect_stdout(io.StringIO()):
                ble_inspector.save_csv_report(destination, report)
            with destination.open(newline="", encoding="utf-8") as source:
                row = next(csv.DictReader(source))
            self.assertEqual(row["device_address"], "AA:BB")
            self.assertEqual(row["hex"], "41")
            self.assertEqual(row["elapsed_ms"], "2.5")

    def test_inventory_csv_and_markdown_exports(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            inventory_path = Path(temp_dir) / "inventory.csv"
            markdown_path = Path(temp_dir) / "summary.md"
            report = {
                "status": "inventory_completed",
                "started_at": "now",
                "finished_at": "later",
                "gatt_inventory": [
                    {
                        "uuid": "180f",
                        "name": "Battery Service",
                        "characteristics": [
                            {
                                "uuid": "2a19",
                                "name": "Battery Level",
                                "handle": 3,
                                "properties": ["read"],
                                "readable": True,
                                "descriptors": [],
                            }
                        ],
                    }
                ],
                "gatt_summary": {"service_count": 1},
                "scan_attempts": [{"attempt": 1, "status": "completed", "discovered_count": 1, "matching_count": 1}],
                "scan_summary": {"attempts_made": 1, "matching_count": 1},
                "kali_preflight": [{"name": "BlueZ service", "status": "WARN", "detail": "service inactive"}],
            }
            with redirect_stdout(io.StringIO()):
                ble_inspector.save_inventory_csv(inventory_path, report)
                ble_inspector.save_markdown_report(markdown_path, report)
            with inventory_path.open(newline="", encoding="utf-8") as source:
                row = next(csv.DictReader(source))
            self.assertEqual(row["characteristic_name"], "Battery Level")
            markdown = markdown_path.read_text()
            self.assertTrue(markdown.startswith("# BLE Inspector Session Report"))
            for section in range(1, 11):
                self.assertIn(f"## {section}.", markdown)
            self.assertIn("Suggested follow-up", markdown)

    def test_report_json_writes_readable_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            destination = Path(temp_dir) / "reports" / "result.json"
            report = {"status": "completed", "reads": [{"hex": "41"}]}
            with redirect_stdout(io.StringIO()):
                ble_inspector.save_json_report(destination, report)
            self.assertEqual(json.loads(destination.read_text()), report)


class AsyncCliFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_classic_discovery_uses_optional_pybluez_inquiry(self):
        fake_bluetooth = ModuleType("bluetooth")
        calls = []

        def discover_devices(**kwargs):
            calls.append(kwargs)
            return [("AA:BB:CC:DD:EE:FF", "Classic Headphones")]

        fake_bluetooth.discover_devices = discover_devices
        with patch.dict("sys.modules", {"bluetooth": fake_bluetooth}):
            devices = await ble_inspector.discover_classic_devices(1.2)
        self.assertEqual(calls, [{"duration": 2, "lookup_names": True, "flush_cache": True}])
        self.assertEqual(devices[0].transport, "classic")
        self.assertEqual(devices[0].name, "Classic Headphones")

    async def test_advertisement_details_capture_public_broadcast_fields(self):
        device = SimpleNamespace(name=None, address="AA:BB")
        advertisement = SimpleNamespace(
            local_name="Local Beacon",
            service_uuids=["180f"],
            manufacturer_data={76: b"\x01\x02"},
            service_data={"180f": b"\x03"},
            rssi=-42,
            tx_power=-8,
        )

        class Scanner:
            @staticmethod
            async def discover(timeout, return_adv=False):
                self.assertTrue(return_adv)
                return {"AA:BB": (device, advertisement)}

        args = ble_inspector.parse_args(
            ["--advertisement-details", "--name", "beacon", "--min-rssi", "-50", "--list-only"]
        )
        report = {"reads": []}
        with patch.object(ble_inspector, "BleakScanner", Scanner):
            with redirect_stdout(io.StringIO()):
                await ble_inspector.inspect(args, report)

        discovered = report["devices"][0]
        self.assertEqual(discovered["name"], "Local Beacon")
        self.assertEqual(discovered["rssi_dbm"], -42)
        self.assertEqual(discovered["advertisement"]["manufacturer_data"][0]["company_id"], 76)
        self.assertEqual(discovered["advertisement"]["service_data"][0]["data_hex"], "03")

    async def test_classic_selection_is_discovery_only_not_gatt_connected(self):
        classic_device = SimpleNamespace(
            name="Classic Speaker", address="AA:BB", rssi=None, transport="classic"
        )

        async def classic_discover(scan_time):
            return [classic_device]

        args = ble_inspector.parse_args(["--transport", "classic"])
        report = {"reads": []}
        with (
            patch.object(ble_inspector, "discover_classic_devices", classic_discover),
            patch.object(ble_inspector, "BleakClient", side_effect=AssertionError("must not connect")),
            patch.object(builtins, "input", side_effect=["1"]),
            redirect_stdout(io.StringIO()) as output,
        ):
            await ble_inspector.inspect(args, report)
        self.assertEqual(report["status"], "classic_discovery_only")
        self.assertIn("GATT inventory and characteristic reads are available for BLE", output.getvalue())

    async def test_both_transport_mode_lists_ble_and_classic_separately(self):
        ble_device = SimpleNamespace(name="BLE Sensor", address="11:22")
        classic_device = SimpleNamespace(
            name="Classic Speaker", address="AA:BB", rssi=None, transport="classic"
        )

        class Scanner:
            @staticmethod
            async def discover(timeout):
                return [ble_device]

        async def classic_discover(scan_time):
            return [classic_device]

        args = ble_inspector.parse_args(["--transport", "both", "--list-only"])
        report = {"reads": []}
        with (
            patch.object(ble_inspector, "BleakScanner", Scanner),
            patch.object(ble_inspector, "discover_classic_devices", classic_discover),
            redirect_stdout(io.StringIO()),
        ):
            await ble_inspector.inspect(args, report)

        self.assertEqual(
            [item["transport"] for item in report["devices"]], ["ble", "classic"]
        )
        self.assertEqual(report["scan_summary"]["matching_by_transport"], {"ble": 1, "classic": 1})

    async def test_alphabetical_sort_is_case_insensitive(self):
        devices = [
            SimpleNamespace(name="zeta", address="1"),
            SimpleNamespace(name="Alpha", address="2"),
            SimpleNamespace(name="beta", address="3"),
        ]

        class Scanner:
            @staticmethod
            async def discover(timeout):
                return devices

        args = ble_inspector.parse_args(["--sort-name", "--list-only"])
        report = {"reads": []}
        with patch.object(ble_inspector, "BleakScanner", Scanner):
            with redirect_stdout(io.StringIO()):
                await ble_inspector.inspect(args, report)
        self.assertEqual([d["name"] for d in report["devices"]], ["Alpha", "beta", "zeta"])

    async def test_scan_retries_once_and_records_attempt_history(self):
        device = SimpleNamespace(name="Retry Sensor", address="AA:BB", rssi=-58)
        scan_calls = []

        class Scanner:
            @staticmethod
            async def discover(timeout):
                scan_calls.append(timeout)
                return [] if len(scan_calls) == 1 else [device]

        args = ble_inspector.parse_args(
            ["--scan-attempts", "2", "--retry-delay", "0.2", "--list-only"]
        )
        report = {"reads": []}
        with patch.object(ble_inspector, "BleakScanner", Scanner):
            with redirect_stdout(io.StringIO()):
                await ble_inspector.inspect(args, report)
        self.assertEqual(scan_calls, [8.0, 8.0])
        self.assertEqual(report["scan_summary"]["attempts_made"], 2)
        self.assertEqual(report["scan_attempts"][0]["matching_count"], 0)
        self.assertEqual(report["scan_attempts"][1]["matching_count"], 1)

    async def test_rssi_sort_places_strong_devices_first_and_unknown_last(self):
        devices = [
            SimpleNamespace(name="Weak", address="11", rssi=-82),
            SimpleNamespace(name="Unknown", address="33"),
            SimpleNamespace(name="Strong", address="22", rssi=-41),
        ]

        class Scanner:
            @staticmethod
            async def discover(timeout):
                return devices

        args = ble_inspector.parse_args(["--sort-rssi", "--list-only"])
        report = {"reads": []}
        with patch.object(ble_inspector, "BleakScanner", Scanner):
            with redirect_stdout(io.StringIO()):
                await ble_inspector.inspect(args, report)
        self.assertEqual([d["address"] for d in report["devices"]], ["22", "11", "33"])

    async def test_list_only_filters_without_connecting(self):
        matching = SimpleNamespace(name="Sensor One", address="AA:BB", rssi=-48)
        other = SimpleNamespace(name="Other", address="CC:DD", rssi=-70)

        class Scanner:
            @staticmethod
            async def discover(timeout):
                self.assertEqual(timeout, 5.0)
                return [matching, other]

        args = ble_inspector.parse_args(["--scan-time", "5", "--name", "sensor", "--list-only"])
        report = {"reads": []}
        with patch.object(ble_inspector, "BleakScanner", Scanner):
            with redirect_stdout(io.StringIO()) as output:
                await ble_inspector.inspect(args, report)

        self.assertEqual([d["address"] for d in report["devices"]], ["AA:BB"])
        self.assertEqual(report["devices"][0]["rssi_dbm"], -48)
        self.assertEqual(report["scan_summary"]["discovered_count"], 2)
        self.assertEqual(report["scan_summary"]["filtered_out_count"], 1)
        self.assertIn("List-only mode", output.getvalue())
        self.assertNotIn("selected_device", report)

    async def test_inventory_mode_includes_all_properties_without_reads(self):
        device = SimpleNamespace(name="Test Sensor", address="AA:BB")

        class Scanner:
            @staticmethod
            async def discover(timeout):
                return [device]

        class Client:
            def __init__(self, selected, **kwargs):
                readable = SimpleNamespace(
                    uuid="00002a19-0000-1000-8000-00805f9b34fb",
                    handle=12,
                    properties=["read"],
                    descriptors=[SimpleNamespace(uuid="2901", handle=13)],
                )
                write_only = SimpleNamespace(
                    uuid="write-uuid", handle=14, properties=["write"]
                )
                self.services = [
                    SimpleNamespace(
                        uuid="0000180f-0000-1000-8000-00805f9b34fb",
                        characteristics=[readable, write_only],
                    )
                ]

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def read_gatt_char(self, characteristic):
                raise AssertionError("Inventory mode must not read values")

        args = ble_inspector.parse_args(["--inventory-only"])
        report = {"reads": []}
        with (
            patch.object(ble_inspector, "BleakScanner", Scanner),
            patch.object(ble_inspector, "BleakClient", Client),
            patch.object(builtins, "input", side_effect=["1", "y"]),
            redirect_stdout(io.StringIO()) as output,
        ):
            await ble_inspector.inspect(args, report)

        characteristics = report["gatt_inventory"][0]["characteristics"]
        self.assertEqual([item["readable"] for item in characteristics], [True, False])
        self.assertEqual(characteristics[0]["descriptors"][0]["uuid"], "2901")
        self.assertEqual(characteristics[0]["name"], "Battery Level")
        self.assertEqual(report["gatt_inventory"][0]["name"], "Battery Service")
        self.assertEqual(report["gatt_summary"]["characteristic_count"], 2)
        self.assertEqual(report["gatt_summary"]["descriptor_count"], 1)
        self.assertEqual(report["reads"], [])
        self.assertEqual(report["status"], "inventory_completed")
        self.assertIn("no characteristic values were read", output.getvalue())

    async def test_cli_selectors_and_options_avoid_interactive_prompts(self):
        device = SimpleNamespace(name="Chosen Sensor", address="AA:BB")
        read_calls = []
        client_timeouts = []

        class Scanner:
            @staticmethod
            async def discover(timeout):
                return [device]

        class Client:
            def __init__(self, selected, **kwargs):
                client_timeouts.append(kwargs.get("timeout"))
                characteristic = SimpleNamespace(
                    uuid="00002a19-0000-1000-8000-00805f9b34fb",
                    properties=["read"],
                    descriptors=[],
                    handle=8,
                )
                self.services = [
                    SimpleNamespace(
                        uuid="0000180f-0000-1000-8000-00805f9b34fb",
                        characteristics=[characteristic],
                    )
                ]

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def read_gatt_char(self, characteristic):
                read_calls.append(characteristic.uuid)
                return b"ok"

        args = ble_inspector.parse_args(
            ["--address", "aa:bb", "--service-uuid", "180f", "--characteristic", "2a19", "--reads", "4", "--rate", "1", "--connect-timeout", "20", "--stop-after-unchanged", "1"]
        )
        report = {"reads": []}
        with (
            patch.object(ble_inspector, "BleakScanner", Scanner),
            patch.object(ble_inspector, "BleakClient", Client),
            patch.object(builtins, "input", side_effect=["y"]),
            redirect_stdout(io.StringIO()),
        ):
            await ble_inspector.inspect(args, report)

        self.assertEqual(
            read_calls,
            ["00002a19-0000-1000-8000-00805f9b34fb"] * 2,
        )
        self.assertEqual(report["status"], "stopped_after_unchanged")
        self.assertEqual(report["requested_reads"], 4)
        self.assertEqual(report["read_summary"]["successful_reads"], 2)
        self.assertEqual(client_timeouts, [20.0])

    async def test_read_flow_captures_hex_text_and_skips_non_readable(self):
        device = SimpleNamespace(name="Test Sensor", address="AA:BB")
        reads = []

        class Scanner:
            @staticmethod
            async def discover(timeout):
                return [device]

        class Client:
            def __init__(self, selected, **kwargs):
                self.services = [
                    SimpleNamespace(
                        uuid="service-uuid",
                        characteristics=[
                            SimpleNamespace(uuid="read-uuid", properties=["read"]),
                            SimpleNamespace(uuid="write-uuid", properties=["write"]),
                        ],
                    )
                ]

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def read_gatt_char(self, characteristic):
                self_outer.assertEqual(characteristic.uuid, "read-uuid")
                reads.append(characteristic.uuid)
                return b"hello"

        self_outer = self
        args = ble_inspector.parse_args([])
        report = {"reads": []}
        prompts = ["1", "y", "1", "2", "1"]
        with (
            patch.object(ble_inspector, "BleakScanner", Scanner),
            patch.object(ble_inspector, "BleakClient", Client),
            patch.object(builtins, "input", side_effect=prompts),
            redirect_stdout(io.StringIO()) as output,
        ):
            await ble_inspector.inspect(args, report)

        self.assertEqual(reads, ["read-uuid", "read-uuid"])
        self.assertEqual([entry["hex"] for entry in report["reads"]], ["68 65 6c 6c 6f"] * 2)
        self.assertEqual(report["reads"][0]["utf8"], "hello")
        self.assertIsNone(report["reads"][0]["changed_from_previous"])
        self.assertFalse(report["reads"][1]["changed_from_previous"])
        self.assertGreaterEqual(report["reads"][0]["elapsed_ms"], 0)
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["read_summary"]["successful_reads"], 2)
        self.assertEqual(report["read_summary"]["unchanged_reads"], 1)
        self.assertIn("UTF-8: hello", output.getvalue())


if __name__ == "__main__":
    unittest.main()
