import sqlite3
import json
from datetime import datetime, timezone
from contextlib import closing
from agent.config import DB_PATH, HISTORY_AGGREGATION_SECONDS
from agent.polling import get_polling_intervals, polling_interval

FAILURE_THRESHOLD = 3
RECOVERY_THRESHOLD = 2


def now():
    return datetime.now(timezone.utc).isoformat()


def initialize_database(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_key TEXT NOT NULL,
            title TEXT NOT NULL,
            layer TEXT NOT NULL,
            device_mac TEXT,
            opened_at TEXT NOT NULL,
            detected_at TEXT NOT NULL,
            resolved_at TEXT,
            resolution_reason TEXT
        )
    """)

    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS
        idx_open_incident
        ON incidents(incident_key)
        WHERE resolved_at IS NULL
    """)


def fresh(rows, max_age=300, max_span=900):
    if not rows:
        return False

    newest = datetime.fromisoformat(rows[0]["timestamp"])
    oldest = datetime.fromisoformat(rows[-1]["timestamp"])

    age = (
        datetime.now(timezone.utc) - newest
    ).total_seconds()

    span = (newest - oldest).total_seconds()

    return 0 <= age <= max_age and span <= max_span


def evaluate_signal(
    conn,
    key,
    title,
    layer,
    rows,
    values,
    device_mac=None,
    max_age=300,
    max_span=900
):

    failures = values[:FAILURE_THRESHOLD]
    successes = values[:RECOVERY_THRESHOLD]

    if (
        len(failures) == FAILURE_THRESHOLD
        and all(value is False for value in failures)
        and fresh(
            rows[:FAILURE_THRESHOLD],
            max_age=max_age,
            max_span=max_span
        )
    ):

        cursor = conn.execute("""
            INSERT OR IGNORE INTO incidents (
                incident_key,
                title,
                layer,
                device_mac,
                opened_at,
                detected_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            key,
            title,
            layer,
            device_mac,
            rows[FAILURE_THRESHOLD - 1]["timestamp"],
            now()
        ))

        if cursor.rowcount:
            print(f"INCIDENT OPENED: {title}")

    elif (
        len(successes) == RECOVERY_THRESHOLD
        and all(value is True for value in successes)
        and fresh(
            rows[:RECOVERY_THRESHOLD],
            max_age=max_age,
            max_span=max_span
        )
    ):

        cursor = conn.execute("""
            UPDATE incidents
            SET resolved_at = ?,
                resolution_reason = ?
            WHERE incident_key = ?
            AND resolved_at IS NULL
        """, (
            now(),
            "Successful probe recovery",
            key
        ))

        if cursor.rowcount:
            print(f"INCIDENT RECOVERED: {title}")


def internet_signal(sample):
    gateway = sample.get("gateway", {}).get("reachable")
    primary = sample.get("primary", {}).get("reachable")
    secondary = sample.get("secondary", {}).get("reachable")

    if primary is True or secondary is True:
        return True

    if (
        gateway is True
        and primary is False
        and secondary is False
    ):
        return False

    return None


def dns_signal(sample):
    dns = sample.get("dns", {}).get("resolved")

    if dns is True:
        return True

    if dns is False and internet_signal(sample) is True:
        return False

    return None


def evaluate_network(conn):
    rows = conn.execute("""
        SELECT timestamp, payload
        FROM metrics
        ORDER BY timestamp DESC
        LIMIT 3
    """).fetchall()

    samples = [
        json.loads(row["payload"])
        for row in rows
    ]

    evaluate_signal(
        conn,
        "gateway",
        "Gateway ICMP probe failure",
        "L3",
        rows,
        [
            sample.get("gateway", {}).get("reachable")
            for sample in samples
        ]
    )

    evaluate_signal(
        conn,
        "internet",
        "External connectivity probe failure",
        "L3",
        rows,
        [internet_signal(sample) for sample in samples]
    )

    evaluate_signal(
        conn,
        "dns",
        "DNS resolution failure",
        "L7",
        rows,
        [dns_signal(sample) for sample in samples]
    )


def evaluate_devices(conn):
    intervals = get_polling_intervals()
    devices = conn.execute("""
        SELECT mac, ip, name, category
        FROM devices
        WHERE monitor_enabled = 1
    """).fetchall()

    for device in devices:
        interval = polling_interval(device["category"], intervals)

        rows = conn.execute("""
            SELECT *
            FROM device_checks
            WHERE mac = ?
            ORDER BY timestamp DESC
            LIMIT 3
        """, (device["mac"],)).fetchall()

        # A single missed reply or an unmeasured window is not a failure.
        values = [
            None
            if row["error"]
            or row["ip"] != device["ip"]
            or (
                "status" in row.keys()
                and row["status"] in ("missed_response", "unknown")
            )
            else bool(row["reachable"])
            for row in rows
        ]

        evaluate_signal(
            conn,
            f"device:{device['mac']}",
            "Device ICMP probe failure",
            "L3",
            rows,
            values,
            device["mac"],
            max_age=max(HISTORY_AGGREGATION_SECONDS * 5, interval * 4),
            max_span=max(HISTORY_AGGREGATION_SECONDS * 15, interval * 3)
        )

    conn.execute("""
        UPDATE incidents
        SET resolved_at = ?,
            resolution_reason = 'Monitoring disabled'
        WHERE device_mac IS NOT NULL
        AND resolved_at IS NULL
        AND device_mac IN (
            SELECT mac
            FROM devices
            WHERE monitor_enabled = 0
        )
    """, (now(),))


def main():
    with closing(sqlite3.connect(
        DB_PATH,
        timeout=10
    )) as conn:

        conn.row_factory = sqlite3.Row

        with conn:
            initialize_database(conn)
            evaluate_network(conn)
            evaluate_devices(conn)



if __name__ == "__main__":
    main()