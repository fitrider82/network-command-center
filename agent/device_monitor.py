import sqlite3
import ipaddress
from datetime import datetime, timezone
from contextlib import closing
from agent.config import DB_PATH, get_network
from agent.monitor import ping

NETWORK = get_network()


def initialize_database():
    with closing(sqlite3.connect(DB_PATH)) as conn:
        with conn:

            columns = conn.execute(
                "PRAGMA table_info(devices)"
            ).fetchall()

            column_names = [column[1] for column in columns]

            if "monitor_enabled" not in column_names:
                conn.execute("""
                    ALTER TABLE devices
                    ADD COLUMN monitor_enabled
                    INTEGER NOT NULL DEFAULT 0
                """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS device_checks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    mac TEXT NOT NULL,
                    ip TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    reachable INTEGER NOT NULL,
                    avg_ms REAL,
                    packet_loss_pct REAL,
                    error TEXT
                )
            """)

            conn.execute("""
                CREATE INDEX IF NOT EXISTS
                idx_device_checks_mac_timestamp
                ON device_checks(mac, timestamp)
            """)


def get_monitored_devices():
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.row_factory = sqlite3.Row

        return [
            dict(row)
            for row in conn.execute("""
                SELECT mac, ip, name
                FROM devices
                WHERE monitor_enabled = 1
            """).fetchall()
        ]


def save_check(device, result):
    timestamp = datetime.now(timezone.utc).isoformat()

    with closing(sqlite3.connect(DB_PATH, timeout=10)) as conn:
        with conn:
            conn.execute("""
                INSERT INTO device_checks (
                    mac,
                    ip,
                    timestamp,
                    reachable,
                    avg_ms,
                    packet_loss_pct,
                    error
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                device["mac"],
                device["ip"],
                timestamp,
                int(result.get("reachable", False)),
                result.get("avg_ms"),
                result.get("packet_loss_pct"),
                result.get("error")
            ))

    DB_PATH.chmod(0o600)


def main():
    initialize_database()

    devices = get_monitored_devices()

    print(f"Monitoring {len(devices)} selected devices.")

    for device in devices:
        try:
            address = ipaddress.IPv4Address(device["ip"])

            if address not in NETWORK:
                print(f"Skipping out-of-subnet IP: {address}")
                continue

            result = ping(device["ip"])

            save_check(device, result)

            status = (
                "Responding"
                if result.get("reachable")
                else "No ICMP response"
            )

            print(
                device["name"] or device["ip"],
                "|", status,
                "|", result.get("avg_ms"), "ms"
            )

        except Exception as error:
            print(f"Error monitoring {device['ip']}: {error}")


if __name__ == "__main__":
    main()