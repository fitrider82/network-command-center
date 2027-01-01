import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from agent import polling
from agent.device_monitor import DeviceMonitor


class PollingSettingsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "metrics.db"
        patcher = patch("agent.polling.DB_PATH", self.database)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_intervals_match_device_profiles(self):
        self.assertEqual(polling.get_polling_intervals(), {
            "Gateway / Router": 3,
            "Internet Endpoint": 3,
            "Access Point": 5,
            "NAS / Server": 5,
            "Computer": 10,
            "Wired Camera": 30,
            "Battery Camera": 120,
            "Mobile": 60,
            "Smart Home / IoT": 120,
            "Uncategorized / Other": 60,
        })

    def test_legacy_categories_keep_their_original_classification(self):
        self.assertEqual(polling.polling_group("Network"), "Gateway / Router")
        self.assertEqual(polling.polling_group("Camera"), "Wired Camera")
        self.assertEqual(polling.polling_group("Server"), "NAS / Server")
        self.assertEqual(polling.polling_group("Printer"), "Uncategorized / Other")

    def test_intervals_persist_and_are_used_by_category_aliases(self):
        intervals = polling.get_polling_intervals()
        intervals["Smart Home / IoT"] = 45
        polling.save_polling_intervals(intervals)

        self.assertEqual(
            polling.polling_interval("Smart Home"),
            45
        )
        self.assertEqual(
            polling.polling_interval("IoT"),
            45
        )

    def test_invalid_or_incomplete_settings_are_rejected(self):
        intervals = polling.get_polling_intervals()

        with self.assertRaises(ValueError):
            polling.save_polling_intervals({
                "Gateway / Router": 3
            })

        intervals["Computer"] = 0
        with self.assertRaises(ValueError):
            polling.save_polling_intervals(intervals)


class PollingScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_due_devices_are_probed(self):
        monitor = DeviceMonitor()
        now = datetime.now(timezone.utc)
        monitor.states = {
            "fast": {
                "last_checked": (
                    now - timedelta(seconds=4)
                ).isoformat()
            },
            "slow": {
                "last_checked": (
                    now - timedelta(seconds=4)
                ).isoformat()
            },
        }
        devices = [
            {
                "mac": "fast",
                "ip": "192.0.2.10",
                "category": "Gateway / Router",
                "monitor_enabled": 1,
            },
            {
                "mac": "slow",
                "ip": "192.0.2.11",
                "category": "Computer",
                "monitor_enabled": 1,
            },
        ]

        monitor.probe_device = AsyncMock()
        monitor.publish = lambda _devices: None

        with (
            patch("agent.device_monitor.get_devices", return_value=devices),
            patch(
                "agent.device_monitor.get_polling_intervals",
                return_value=polling.DEFAULT_POLLING_INTERVALS
            )
        ):
            await monitor.probe_cycle()

        probed = [
            call.args[0]["mac"]
            for call in monitor.probe_device.await_args_list
        ]
        self.assertEqual(probed, ["fast"])

    async def test_category_change_applies_the_new_interval_immediately(self):
        monitor = DeviceMonitor()
        last_checked = (
            datetime.now(timezone.utc) - timedelta(seconds=4)
        ).isoformat()
        monitor.states["device"] = {"last_checked": last_checked}
        device = {
            "mac": "device",
            "ip": "192.0.2.10",
            "category": "Computer",
            "monitor_enabled": 1,
        }

        monitor.probe_device = AsyncMock()
        monitor.publish = lambda _devices: None

        intervals = {
            **polling.DEFAULT_POLLING_INTERVALS,
            "Computer": 3
        }
        with (
            patch("agent.device_monitor.get_devices", return_value=[device]),
            patch(
                "agent.device_monitor.get_polling_intervals",
                return_value=intervals
            )
        ):
            await monitor.probe_cycle()

        monitor.probe_device.assert_awaited_once_with(device)
        self.assertEqual(
            monitor.intervals["Computer"],
            3
        )

    async def test_internet_endpoint_uses_configured_interval(self):
        monitor = DeviceMonitor()
        last_checked = (
            datetime.now(timezone.utc) - timedelta(seconds=4)
        ).isoformat()
        monitor.endpoint_states = {
            "primary": {"last_checked": last_checked},
            "secondary": {"last_checked": last_checked},
        }
        monitor.intervals = {
            **polling.DEFAULT_POLLING_INTERVALS,
            "Internet Endpoint": 5
        }

        with patch("agent.device_monitor.ping_once") as ping:
            await monitor.probe_endpoints_cycle()
            ping.assert_not_called()

            monitor.intervals["Internet Endpoint"] = 3
            ping.return_value = {
                "reachable": True,
                "avg_ms": 1.2,
                "packet_loss_pct": 0,
                "error": None,
            }
            await monitor.probe_endpoints_cycle()

        self.assertEqual(ping.call_count, 2)
        self.assertEqual(
            monitor.endpoint_states["primary"]["poll_interval_seconds"],
            3
        )

    def test_published_stale_window_matches_device_interval(self):
        monitor = DeviceMonitor()
        monitor.intervals = polling.DEFAULT_POLLING_INTERVALS
        monitor.states["battery"] = {
            "status": "reachable",
            "last_checked": datetime.now(timezone.utc).isoformat(),
        }
        device = {
            "mac": "battery",
            "ip": "192.0.2.50",
            "category": "Battery Camera",
            "monitor_enabled": 1,
            "last_seen": datetime.now(timezone.utc).isoformat(),
        }

        with patch("agent.device_monitor.write_live_state") as write:
            monitor.publish([device])

        record = write.call_args.args[0]["devices"][0]
        self.assertEqual(record["poll_interval_seconds"], 120)
        self.assertEqual(record["stale_after_seconds"], 360)


if __name__ == "__main__":
    unittest.main()
