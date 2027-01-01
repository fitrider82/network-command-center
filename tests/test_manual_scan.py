import importlib.util
import re
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from agent import manual_scan, manual_scan_state as state
from api.main import monitoring_snapshot

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def minutes_ago(minutes):
    return (
        datetime.now(timezone.utc) - timedelta(minutes=minutes)
    ).isoformat()


class ScanStateTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)

        for name in (
            "REQUEST_FILE", "STATUS_FILE", "LOCK_FILE", "WORKER_LOCK_FILE"
        ):
            patcher = patch.object(state, name, root / name.lower())
            patcher.start()
            self.addCleanup(patcher.stop)


class AbandonedScanTests(ScanStateTestCase):
    def test_dead_worker_job_fails_and_a_new_scan_can_be_queued(self):
        state.write_status({
            "job_id": "old", "status": "running",
            "message": "Discovering", "started_at": minutes_ago(1),
        })

        self.assertEqual(state.get_status()["status"], "failed")
        self.assertNotEqual(state.queue_scan()["job_id"], "old")

    def test_job_with_a_live_worker_is_left_running(self):
        state.queue_scan()

        with state.worker_lock() as acquired:
            self.assertTrue(acquired)
            state.begin_scan()
            self.assertEqual(state.get_status()["status"], "running")

    def test_request_no_worker_picks_up_times_out_with_advice(self):
        state.queue_scan()

        with patch.object(state, "QUEUE_TIMEOUT_SECONDS", -1):
            result = state.get_status()

        self.assertEqual(result["status"], "failed")
        self.assertIn("manual-scan.path", result["message"])
        self.assertFalse(state.REQUEST_FILE.exists())


class ManualScanWorkerTests(ScanStateTestCase):
    def run_scan(self, *stages):
        state.queue_scan()

        with patch.object(manual_scan, "STAGES", stages):
            manual_scan.main()

        return state.get_status()

    def test_real_device_check_stage_finishes_after_one_pass(self):
        devices = [{"ip": "192.0.2.10", "monitor_enabled": 1}]

        with (
            patch("agent.device_checks.get_devices", return_value=devices),
            patch(
                "agent.device_checks.probe_address",
                return_value={"reachable": True, "error": None}
            )
        ):
            result = self.run_scan(("Checking", manual_scan.check_devices))

        self.assertEqual(result["status"], "completed")
        self.assertIn("1 of 1", result["results"][0])

    def test_stage_error_is_reported_and_later_stages_still_run(self):
        def broken(_report):
            raise RuntimeError("arp-scan failed: permission denied")

        result = self.run_scan(
            ("Discovery", broken), ("Checks", lambda _report: "done")
        )

        self.assertEqual(result["status"], "completed_with_errors")
        self.assertIn("permission denied", result["errors"][0])
        self.assertEqual(result["results"], ["done"])

    def test_hung_stage_is_stopped_by_the_time_limit(self):
        with patch.object(manual_scan, "MANUAL_SCAN_TIMEOUT_SECONDS", 1):
            result = self.run_scan(("Hang", lambda _report: time.sleep(5)))

        self.assertEqual(result["status"], "failed")
        self.assertIn("time limit", result["message"])


class MonitoringFreshnessTests(unittest.TestCase):
    def test_old_snapshot_is_reported_offline(self):
        snapshot = {
            "generated_at": minutes_ago(5),
            "stale_after_seconds": 9,
            "health": "healthy",
            "devices": [],
        }

        with patch("api.main.read_live_state", return_value=snapshot):
            result = monitoring_snapshot()

        self.assertTrue(result["stale"])
        self.assertEqual(result["health"], "offline")


class UnitFileTests(unittest.TestCase):
    def test_every_python_unit_runs_an_importable_module(self):
        # Running agent/x.py by path cannot import the "agent" package.
        units = (PROJECT_ROOT / "deploy" / "systemd").glob("*.service")

        for unit in units:
            command = re.search(
                r"^ExecStart=(.+)$", unit.read_text(), re.MULTILINE
            ).group(1)
            module = re.search(r"python (?:-u )?-m ([\w.]+)", command)

            with self.subTest(unit=unit.name):
                self.assertIsNotNone(module, command)
                self.assertIsNotNone(
                    importlib.util.find_spec(module.group(1))
                )


if __name__ == "__main__":
    unittest.main()
