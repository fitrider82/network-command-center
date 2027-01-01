import os
import subprocess
import sqlite3
import re
import fcntl
import time
from datetime import datetime, timezone
from pathlib import Path
from agent.config import (
    ARP_SCAN_BINARY,
    DATA_DIR,
    DB_PATH,
    NETWORK_INTERFACE
)

SCAN_LOCK_PATH = Path(DATA_DIR) / "network-scan.lock"
SCAN_COMMAND_TIMEOUT_SECONDS = 120


class ScanInProgressError(RuntimeError):
    pass


def initialize_database():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS devices (
                mac TEXT PRIMARY KEY,
                ip TEXT NOT NULL,
                manufacturer TEXT,
                name TEXT,
                category TEXT NOT NULL DEFAULT 'Uncategorized',
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                monitor_enabled INTEGER NOT NULL DEFAULT 1
            )
        """)

        columns = [
            row[1]
            for row in conn.execute("PRAGMA table_info(devices)")
        ]

        if "monitor_enabled" not in columns:
            conn.execute("""
                ALTER TABLE devices
                ADD COLUMN monitor_enabled
                INTEGER NOT NULL DEFAULT 1
            """)


def _acquire_scan_lock(lock, wait_seconds):
    deadline = time.monotonic() + wait_seconds

    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError as error:
            if time.monotonic() >= deadline:
                raise ScanInProgressError(
                    "Another network scan is still running"
                ) from error

        time.sleep(0.5)


def _run_arp_scan():
    command = [
        ARP_SCAN_BINARY,
        f"--interface={NETWORK_INTERFACE}",
        "--localnet"
    ]

    if os.geteuid() != 0:
        # -n: fail immediately rather than wait for a password that never comes.
        command = ["sudo", "-n", *command]

    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=True,
            timeout=SCAN_COMMAND_TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f"arp-scan did not finish within {SCAN_COMMAND_TIMEOUT_SECONDS}s"
        ) from error
    except subprocess.CalledProcessError as error:
        lines = (error.stderr or "").strip().splitlines()
        reason = lines[0] if lines else f"exit status {error.returncode}"
        raise RuntimeError(
            f"arp-scan failed: {reason}. Check NCCC_ARP_SCAN_BINARY, "
            "NCCC_NETWORK_INTERFACE and the arp-scan sudoers rule."
        ) from error


def scan_network(lock_wait_seconds=0):
    SCAN_LOCK_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)

    with SCAN_LOCK_PATH.open("a+") as lock:
        _acquire_scan_lock(lock, lock_wait_seconds)
        result = _run_arp_scan()

    devices = {}

    pattern = re.compile(
        r"^(\d+\.\d+\.\d+\.\d+)\s+"
        r"([0-9a-fA-F:]{17})\s*(.*)$"
    )

    for line in result.stdout.splitlines():
        match = pattern.match(line)

        if match:
            ip, mac, manufacturer = match.groups()
            mac = mac.lower()

            manufacturer = re.sub(
                r"\s*\(DUP: \d+\)",
                "",
                manufacturer
            ).strip()

            devices[mac] = {
                "ip": ip,
                "mac": mac,
                "manufacturer": manufacturer
            }

    return list(devices.values())


def save_devices(devices):
    timestamp = datetime.now(timezone.utc).isoformat()

    with sqlite3.connect(DB_PATH, timeout=10) as conn:
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executemany("""
            INSERT INTO devices (
                mac,
                ip,
                manufacturer,
                first_seen,
                last_seen,
                monitor_enabled
            )
            VALUES (?, ?, ?, ?, ?, 1)

            ON CONFLICT(mac) DO UPDATE SET
                ip = excluded.ip,
                manufacturer = excluded.manufacturer,
                last_seen = excluded.last_seen
        """, [
            (
                device["mac"],
                device["ip"],
                device["manufacturer"],
                timestamp,
                timestamp
            )
            for device in devices
        ])

    DB_PATH.chmod(0o600)


def main():
    initialize_database()

    print("Scanning local network...")

    try:
        devices = scan_network()
    except ScanInProgressError as error:
        print(f"Skipped: {error}.")
        return

    save_devices(devices)

    print(f"Discovered {len(devices)} unique devices.")

    for device in devices:
        print(
            device["ip"],
            device["mac"],
            device["manufacturer"]
        )


if __name__ == "__main__":
    main()