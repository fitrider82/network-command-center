"""Continuous monitoring daemon. Use agent.device_checks for a single pass."""
import asyncio
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from statistics import fmean

from agent.config import (
    DB_PATH,
    DISCOVERY_INTERVAL_SECONDS,
    get_network,
    HISTORY_AGGREGATION_SECONDS,
    MONITOR_FAILURE_THRESHOLD,
    MONITOR_INTERVAL_SECONDS,
    MONITOR_MAX_CONCURRENCY,
    MONITOR_PROBE_TIMEOUT_SECONDS,
    PRIMARY_PING_TARGET,
    SECONDARY_PING_TARGET,
)
from agent.device_checks import get_devices, probe_address
from agent.live_state import write_live_state
from agent.monitor import ping_once
from agent.polling import (
    get_polling_intervals,
    initialize_database as initialize_polling,
    polling_interval,
)
from agent.scanner import (
    ScanInProgressError,
    initialize_database as initialize_devices,
    save_devices,
    scan_network,
)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def initialize_database():
    initialize_devices()

    with closing(sqlite3.connect(DB_PATH, timeout=10)) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS device_checks (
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
                probe_count INTEGER NOT NULL DEFAULT 1
            )
        """)

        columns = {
            row[1] for row in conn.execute("PRAGMA table_info(device_checks)")
        }
        for column, definition in (
            ("status", "TEXT"),
            ("evidence", "TEXT"),
            ("probe_count", "INTEGER NOT NULL DEFAULT 1"),
        ):
            if column not in columns:
                conn.execute(
                    f"ALTER TABLE device_checks ADD COLUMN {column} {definition}"
                )

        conn.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_device_checks_mac_timestamp
            ON device_checks(mac, timestamp)
        """)
        initialize_polling(conn)
        conn.commit()

    DB_PATH.chmod(0o600)


class DeviceMonitor:
    def __init__(self):
        self.network = get_network()
        self.states = {}
        self.aggregates = {}
        self.arp_evidence = {}
        self.started_at = utc_now()
        self.last_cycle_at = None
        self.last_discovery_at = None
        self.discovery_error = None
        self.monitor_error = None
        self.devices = []
        self.intervals = get_polling_intervals()
        self.endpoint_states = {}
        # The default executor has only 8 threads on a Pi 4 and is shared with
        # discovery and history writes, so probes get their own.
        self.probe_pool = ThreadPoolExecutor(
            max_workers=MONITOR_MAX_CONCURRENCY,
            thread_name_prefix="probe",
        )

    def publish(self, devices):
        now = utc_now()
        records = []

        for device in devices:
            state = self.states.setdefault(
                device["mac"],
                {
                    "status": (
                        "unknown"
                        if device["monitor_enabled"]
                        else "not_monitored"
                    ),
                    "evidence": None,
                    "consecutive_failures": 0,
                }
            )
            interval = polling_interval(device["category"], self.intervals)
            records.append({
                **device,
                **state,
                "last_seen": device["last_seen"],
                "poll_interval_seconds": interval,
                "stale_after_seconds": interval * 3,
            })

        statuses = [
            item["status"]
            for item in records
            if item["monitor_enabled"]
        ]
        errors = []
        if self.monitor_error:
            errors.append(f"Monitoring: {self.monitor_error}")
        if self.discovery_error:
            errors.append(f"Discovery: {self.discovery_error}")

        check_errors = {}
        for item in records:
            if item["monitor_enabled"] and item.get("check_error"):
                message = item["check_error"]
                check_errors[message] = check_errors.get(message, 0) + 1
        errors.extend(
            f"{count} device(s): {message}"
            for message, count in check_errors.items()
        )

        healthy = (
            self.last_cycle_at is not None
            and not errors
            and all(status != "unknown" for status in statuses)
        )

        write_live_state({
            "version": 1,
            "generated_at": now,
            "started_at": self.started_at,
            "interval_seconds": MONITOR_INTERVAL_SECONDS,
            "polling_intervals": self.intervals,
            "discovery_interval_seconds": DISCOVERY_INTERVAL_SECONDS,
            "aggregation_seconds": HISTORY_AGGREGATION_SECONDS,
            "stale_after_seconds": max(2, MONITOR_INTERVAL_SECONDS * 3),
            "last_cycle_at": self.last_cycle_at,
            "last_discovery_at": self.last_discovery_at,
            "discovery_error": self.discovery_error,
            "monitor_error": self.monitor_error,
            "errors": errors,
            "health": "healthy" if healthy else "degraded",
            "monitored_devices": len(statuses),
            "endpoints": self.endpoint_states,
            "devices": records,
        })

    async def probe_device(self, device):
        if not device["monitor_enabled"]:
            self.states[device["mac"]] = {
                "status": "not_monitored",
                "evidence": None,
                "consecutive_failures": 0,
                "last_checked": self.states.get(device["mac"], {}).get(
                    "last_checked"
                ),
                "latency_ms": None,
            }
            return

        result = await asyncio.get_running_loop().run_in_executor(
            self.probe_pool,
            probe_address,
            device["ip"],
            self.network,
        )
        checked_at = utc_now()

        previous = self.states.get(device["mac"], {})
        failures = previous.get("consecutive_failures", 0)
        if result.get("reachable"):
            failures = 0
        elif not result.get("error"):
            failures += 1

        arp = self.arp_evidence.get(device["ip"])
        fresh_arp = bool(
            arp
            and arp["mac"] == device["mac"]
            and (
                datetime.now(timezone.utc)
                - datetime.fromisoformat(arp["seen_at"])
            ).total_seconds()
            <= DISCOVERY_INTERVAL_SECONDS * 2
        )

        if result.get("reachable"):
            status = "reachable"
            evidence = "icmp"
        elif result.get("error"):
            status = "unknown"
            evidence = None
        elif failures < MONITOR_FAILURE_THRESHOLD:
            status = "missed_response"
            evidence = "arp" if fresh_arp else None
        elif fresh_arp:
            status = "reachable"
            evidence = "arp"
        else:
            status = "unreachable"
            evidence = "icmp"

        state = {
            "status": status,
            "evidence": evidence,
            "consecutive_failures": failures,
            "last_checked": checked_at,
            "checked_ip": device["ip"],
            "latency_ms": result.get("avg_ms"),
            "packet_loss_pct": result.get("packet_loss_pct"),
            "check_error": result.get("error"),
        }
        self.states[device["mac"]] = state
        self.aggregates.setdefault(device["mac"], {
            "mac": device["mac"],
            "ip": device["ip"],
            "measurements": [],
        })["measurements"].append({
            "timestamp": checked_at,
            "status": status,
            "evidence": evidence,
            "reachable": status == "reachable",
            "icmp_reachable": bool(result.get("reachable")),
            "latency_ms": result.get("avg_ms"),
            "packet_loss_pct": result.get("packet_loss_pct"),
            "error": result.get("error"),
        })

    async def probe_cycle(self):
        devices = await asyncio.to_thread(get_devices)
        self.intervals = await asyncio.to_thread(get_polling_intervals)
        semaphore = asyncio.Semaphore(MONITOR_MAX_CONCURRENCY)
        now = datetime.now(timezone.utc).timestamp()
        current_macs = {device["mac"] for device in devices}

        async def limited_probe(device):
            async with semaphore:
                await self.probe_device(device)

        await asyncio.gather(*(
            limited_probe(device)
            for device in devices
            if device["monitor_enabled"]
            and now >= (
                datetime.fromisoformat(
                    self.states.get(device["mac"], {}).get(
                        "last_checked",
                        "1970-01-01T00:00:00+00:00"
                    )
                ).timestamp()
                + polling_interval(device["category"], self.intervals)
            )
        ))

        for device in devices:
            if not device["monitor_enabled"]:
                state = self.states.setdefault(device["mac"], {})
                state.update({
                    "status": "not_monitored",
                    "evidence": None,
                    "consecutive_failures": 0,
                    "latency_ms": None,
                })

        for mac in set(self.states) - current_macs:
            self.states.pop(mac, None)
            self.aggregates.pop(mac, None)

        self.devices = devices
        self.last_cycle_at = utc_now()
        self.monitor_error = None

    async def probe_endpoints_cycle(self):
        interval = polling_interval("Internet Endpoint", self.intervals)
        now = datetime.now(timezone.utc)

        for name, host in (
            ("primary", PRIMARY_PING_TARGET),
            ("secondary", SECONDARY_PING_TARGET),
        ):
            previous = self.endpoint_states.get(name, {})
            last_checked = previous.get("last_checked")
            if (
                host
                and last_checked
                and (now - datetime.fromisoformat(last_checked)).total_seconds()
                < interval
            ):
                continue

            result = await asyncio.get_running_loop().run_in_executor(
                self.probe_pool,
                ping_once,
                host,
                MONITOR_PROBE_TIMEOUT_SECONDS,
            )
            failures = previous.get("consecutive_failures", 0)
            if result.get("reachable"):
                failures = 0
                status = "reachable"
            elif result.get("error"):
                status = "unknown"
            else:
                failures += 1
                status = (
                    "unreachable"
                    if failures >= MONITOR_FAILURE_THRESHOLD
                    else "missed_response"
                )

            self.endpoint_states[name] = {
                **result,
                "status": status,
                "consecutive_failures": failures,
                "last_checked": utc_now(),
                "poll_interval_seconds": interval,
                "stale_after_seconds": interval * 3,
            }

    async def discovery_cycle(self):
        previous_error = self.discovery_error

        try:
            discovered = await asyncio.to_thread(scan_network)
            await asyncio.to_thread(save_devices, discovered)
            seen_at = utc_now()
            # Merge: arp-scan often misses a sleeping host on one pass, and
            # evidence already expires by age.
            self.arp_evidence.update({
                device["ip"]: {
                    "mac": device["mac"],
                    "seen_at": seen_at,
                }
                for device in discovered
            })
            self.last_discovery_at = seen_at
            self.discovery_error = None
        except ScanInProgressError:
            return
        except Exception as error:
            self.discovery_error = str(error)

        if self.discovery_error != previous_error:
            print(
                f"Discovery error: {self.discovery_error}"
                if self.discovery_error else "Discovery recovered.",
                flush=True
            )

    async def monitoring_loop(self):
        while True:
            started = asyncio.get_running_loop().time()
            try:
                await self.probe_cycle()
                await self.probe_endpoints_cycle()
                await asyncio.to_thread(self.publish, self.devices)
            except Exception as error:
                self.monitor_error = str(error)
                print(f"Monitoring error: {error}", flush=True)
                try:
                    await asyncio.to_thread(self.publish, self.devices)
                except Exception as publish_error:
                    print(f"Live state error: {publish_error}", flush=True)

            elapsed = asyncio.get_running_loop().time() - started
            # A one-second scheduler tick allows arbitrary device intervals
            # without republishing the whole dashboard at those intervals.
            await asyncio.sleep(max(0, min(1, MONITOR_INTERVAL_SECONDS) - elapsed))

    async def discovery_loop(self):
        while True:
            started = asyncio.get_running_loop().time()
            await self.discovery_cycle()
            elapsed = asyncio.get_running_loop().time() - started
            await asyncio.sleep(max(0, DISCOVERY_INTERVAL_SECONDS - elapsed))

    def flush_history(self, aggregates):
        timestamp = utc_now()

        with closing(sqlite3.connect(DB_PATH, timeout=15)) as conn:
            conn.execute("PRAGMA busy_timeout = 15000")
            conn.execute("PRAGMA journal_mode = WAL")
            with conn:
                for aggregate in aggregates.values():
                    measurements = aggregate["measurements"]
                    if not measurements:
                        continue

                    latencies = [
                        item["latency_ms"]
                        for item in measurements
                        if item["latency_ms"] is not None
                    ]
                    latest = measurements[-1]
                    answered = [
                        item["icmp_reachable"]
                        for item in measurements
                        if not item["error"]
                    ]
                    conn.execute("""
                        INSERT INTO device_checks (
                            mac, ip, timestamp, reachable, avg_ms,
                            packet_loss_pct, error, status, evidence,
                            probe_count
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        aggregate["mac"],
                        aggregate["ip"],
                        timestamp,
                        int(latest["reachable"]),
                        fmean(latencies) if latencies else None,
                        (
                            answered.count(False) / len(answered) * 100
                            if answered else None
                        ),
                        latest["error"],
                        latest["status"],
                        latest["evidence"],
                        len(measurements),
                    ))

    async def history_loop(self):
        while True:
            await asyncio.sleep(HISTORY_AGGREGATION_SECONDS)
            aggregates = self.aggregates
            self.aggregates = {}
            try:
                await asyncio.to_thread(self.flush_history, aggregates)
            except Exception as error:
                for mac, pending in self.aggregates.items():
                    if mac in aggregates:
                        aggregates[mac]["measurements"].extend(
                            pending["measurements"]
                        )
                    else:
                        aggregates[mac] = pending
                self.aggregates = aggregates
                print(f"Historical aggregation error: {error}", flush=True)

    async def run(self):
        initialize_database()
        print(
            f"Live monitor started: every {MONITOR_INTERVAL_SECONDS}s, "
            f"checked at 1s scheduler resolution, "
            f"discovery every {DISCOVERY_INTERVAL_SECONDS}s.",
            flush=True
        )
        await asyncio.gather(
            self.monitoring_loop(),
            self.discovery_loop(),
            self.history_loop(),
        )


async def run_monitor():
    await DeviceMonitor().run()


def main():
    asyncio.run(run_monitor())


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nDevice monitor stopped.")
