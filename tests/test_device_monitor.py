import asyncio
import ipaddress
import sqlite3
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from agent.config import MONITOR_MAX_CONCURRENCY
from agent.device_monitor import DeviceMonitor
from agent.monitor import ping_once
from agent.scanner import (
    initialize_database as initialize_devices,
    save_devices,
)


DEVICE = {
    "mac": "00:11:22:33:44:55",
    "ip": "192.0.2.10",
    "monitor_enabled": 1,
}
NO_REPLY = {"reachable": False, "packet_loss_pct": 100.0, "error": None}


def documentation_monitor():
    monitor = DeviceMonitor()
    # Independent of whatever network the local .env configures.
    monitor.network = ipaddress.ip_network("192.0.2.0/24")
    return monitor


class SinglePacketProbeTests(unittest.TestCase):
    def test_ping_uses_one_packet_and_configured_timeout(self):
        completed = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="64 bytes from 192.0.2.10: icmp_seq=1 time=1.25 ms\n",
            stderr=""
        )

        with patch("agent.monitor.subprocess.run", return_value=completed) as run:
            result = ping_once("192.0.2.10", 2)

        command = run.call_args.args[0]
        self.assertIn("-c", command)
        self.assertEqual(command[command.index("-c") + 1], "1")
        self.assertEqual(command[command.index("-W") + 1], "2")
        self.assertTrue(result["reachable"])
        self.assertEqual(result["avg_ms"], 1.25)

    def test_missing_reply_is_not_an_execution_error(self):
        # Incident evaluation discards rows that carry an error.
        completed = subprocess.CompletedProcess([], 1, "", "")

        with patch("agent.monitor.subprocess.run", return_value=completed):
            self.assertIsNone(ping_once("192.0.2.10")["error"])


class DeviceStateTests(unittest.IsolatedAsyncioTestCase):
    async def test_probe_cycle_obeys_concurrency_limit(self):
        monitor = documentation_monitor()
        devices = [
            {
                "mac": f"00:11:22:33:{index // 256:02x}:{index % 256:02x}",
                "category": "Computer",
                "monitor_enabled": 1,
            }
            for index in range(100)
        ]
        active = 0
        peak = 0

        async def probe(_device):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.001)
            active -= 1

        monitor.probe_device = probe
        monitor.publish = lambda _devices: None

        with patch(
            "agent.device_monitor.get_devices",
            return_value=devices
        ):
            await monitor.probe_cycle()

        self.assertLessEqual(peak, MONITOR_MAX_CONCURRENCY)
        self.assertGreater(peak, 1)

    async def test_three_consecutive_failures_mark_unreachable(self):
        monitor = documentation_monitor()

        with patch("agent.device_checks.ping_once", return_value=NO_REPLY):
            for expected in (
                "missed_response",
                "missed_response",
                "unreachable",
            ):
                await monitor.probe_device(DEVICE)
                self.assertEqual(
                    monitor.states[DEVICE["mac"]]["status"],
                    expected
                )

    async def test_probe_that_cannot_run_is_unknown_not_unreachable(self):
        monitor = documentation_monitor()
        outside = {**DEVICE, "ip": "198.51.100.10"}

        for _ in range(4):
            await monitor.probe_device(outside)

        self.assertEqual(monitor.states[DEVICE["mac"]]["status"], "unknown")

    async def test_arp_evidence_survives_one_missed_discovery(self):
        monitor = documentation_monitor()
        found = [{"ip": DEVICE["ip"], "mac": DEVICE["mac"]}]

        with (
            patch(
                "agent.device_monitor.scan_network", side_effect=[found, []]
            ),
            patch("agent.device_monitor.save_devices")
        ):
            await monitor.discovery_cycle()
            await monitor.discovery_cycle()

        self.assertIn(DEVICE["ip"], monitor.arp_evidence)

    async def test_fresh_arp_evidence_confirms_layer_two_reachability(self):
        monitor = documentation_monitor()
        monitor.arp_evidence[DEVICE["ip"]] = {
            "mac": DEVICE["mac"],
            "seen_at": datetime.now(timezone.utc).isoformat(),
        }
        monitor.states[DEVICE["mac"]] = {"consecutive_failures": 2}

        with patch("agent.device_checks.ping_once", return_value=NO_REPLY):
            await monitor.probe_device(DEVICE)

        self.assertEqual(
            monitor.states[DEVICE["mac"]]["status"],
            "reachable"
        )
        self.assertEqual(
            monitor.states[DEVICE["mac"]]["evidence"],
            "arp"
        )


class HistoryAggregationTests(unittest.TestCase):
    def test_measurements_are_written_as_one_aggregate_row(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "metrics.db"

            with sqlite3.connect(database) as conn:
                conn.execute("""
                    CREATE TABLE device_checks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        mac TEXT NOT NULL,
                        ip TEXT NOT NULL,
                        timestamp TEXT NOT NULL,
                        reachable INTEGER NOT NULL,
                        avg_ms REAL,
                        packet_loss_pct REAL,
                        error TEXT,
                        status TEXT,
                        evidence TEXT,
                        probe_count INTEGER NOT NULL
                    )
                """)

            measurements = [
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "status": "reachable",
                    "evidence": "icmp",
                    "reachable": True,
                    "icmp_reachable": True,
                    "latency_ms": latency,
                    "packet_loss_pct": 0.0,
                    "error": None,
                }
                for latency in (1.0, 2.0, 3.0)
            ]

            with patch("agent.device_monitor.DB_PATH", database):
                DeviceMonitor().flush_history({
                    "00:11:22:33:44:55": {
                        "mac": "00:11:22:33:44:55",
                        "ip": "192.0.2.10",
                        "measurements": measurements,
                    }
                })

            with sqlite3.connect(database) as conn:
                row = conn.execute("""
                    SELECT COUNT(*) AS count, probe_count, avg_ms
                    FROM device_checks
                """).fetchone()

            self.assertEqual(row, (1, 3, 2.0))


class DiscoveryPreferenceTests(unittest.TestCase):
    def test_new_devices_enable_monitoring_without_resetting_preferences(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "metrics.db"
            device = {
                "mac": "00:11:22:33:44:55",
                "ip": "192.0.2.10",
                "manufacturer": "Example",
            }

            with (
                patch("agent.scanner.DB_PATH", database),
                patch("agent.device_monitor.DB_PATH", database)
            ):
                initialize_devices()
                save_devices([device])

                with sqlite3.connect(database) as conn:
                    enabled = conn.execute(
                        "SELECT monitor_enabled FROM devices"
                    ).fetchone()[0]
                    conn.execute(
                        "UPDATE devices SET monitor_enabled = 0"
                    )

                save_devices([{**device, "manufacturer": "Updated"}])

                with sqlite3.connect(database) as conn:
                    preserved = conn.execute(
                        "SELECT monitor_enabled FROM devices"
                    ).fetchone()[0]

            self.assertEqual(enabled, 1)
            self.assertEqual(preserved, 0)


if __name__ == "__main__":
    unittest.main()
