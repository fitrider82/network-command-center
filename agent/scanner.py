import subprocess
import sqlite3
import re
from datetime import datetime, timezone
from agent.config import ARP_SCAN_BINARY, DB_PATH, NETWORK_INTERFACE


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


def scan_network():
    result = subprocess.run(
        [
            "sudo", ARP_SCAN_BINARY,
            f"--interface={NETWORK_INTERFACE}",
            "--localnet"
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=120
    )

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
        for device in devices:
            conn.execute("""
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
            """, (
                device["mac"],
                device["ip"],
                device["manufacturer"],
                timestamp,
                timestamp
            ))

    DB_PATH.chmod(0o600)


def main():
    initialize_database()

    print("Scanning local network...")

    devices = scan_network()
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