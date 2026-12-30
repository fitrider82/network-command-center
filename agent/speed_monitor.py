import sqlite3
import subprocess
import json
import fcntl
from datetime import datetime, timezone
from contextlib import closing
from agent.config import DATA_DIR, DB_PATH, SPEEDTEST_BINARY

LOCK_PATH = DATA_DIR / "speedtest.lock"


class SpeedTestBusy(Exception):
    pass


def initialize_database():
    with closing(sqlite3.connect(DB_PATH)) as conn:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS speed_tests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    download_mbps REAL NOT NULL,
                    upload_mbps REAL NOT NULL,
                    ping_ms REAL,
                    jitter_ms REAL,
                    server TEXT
                )
            """)


def run_speedtest():
    initialize_database()

    with LOCK_PATH.open("a") as lock:
        try:
            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError:
            raise SpeedTestBusy("Speed test already running")

        result = subprocess.run(
            [
                SPEEDTEST_BINARY,
                "--format=json"
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=120
        )

        data = json.loads(result.stdout)

        metrics = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "download_mbps":
                round(data["download"]["bandwidth"] * 8 / 1000000, 2),
            "upload_mbps":
                round(data["upload"]["bandwidth"] * 8 / 1000000, 2),
            "ping_ms": data["ping"]["latency"],
            "jitter_ms": data["ping"]["jitter"],
            "server": data["server"]["name"]
        }

        with closing(sqlite3.connect(DB_PATH, timeout=10)) as conn:
            with conn:
                conn.execute("""
                    INSERT INTO speed_tests (
                        timestamp,
                        download_mbps,
                        upload_mbps,
                        ping_ms,
                        jitter_ms,
                        server
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    metrics["timestamp"],
                    metrics["download_mbps"],
                    metrics["upload_mbps"],
                    metrics["ping_ms"],
                    metrics["jitter_ms"],
                    metrics["server"]
                ))

        DB_PATH.chmod(0o600)
        return metrics


if __name__ == "__main__":
    try:
        print(json.dumps(run_speedtest(), indent=2))

    except SpeedTestBusy as error:
        print(error)