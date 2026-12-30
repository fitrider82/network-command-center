import sqlite3
import json
import time
from agent.config import COLLECTION_INTERVAL_SECONDS, DATA_DIR, DB_PATH
from agent.monitor import collect_metrics

INTERVAL = COLLECTION_INTERVAL_SECONDS


def initialize_database():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                gateway_ms REAL,
                cloudflare_ms REAL,
                google_ms REAL,
                dns_ms REAL,
                payload TEXT NOT NULL
            )
        """)


def save_metrics(metrics):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            INSERT INTO metrics (
                timestamp,
                gateway_ms,
                cloudflare_ms,
                google_ms,
                dns_ms,
                payload
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            metrics["timestamp"],
            metrics["gateway"].get("avg_ms"),
            metrics["primary"].get("avg_ms"),
            metrics["secondary"].get("avg_ms"),
            metrics["dns"].get("resolution_ms"),
            json.dumps(metrics)
        ))

        DB_PATH.chmod(0o600)


def main():
    initialize_database()

    print("Command Center collector started.")

    while True:
        start = time.monotonic()

        try:
            metrics = collect_metrics()
            save_metrics(metrics)
            print(f"[{metrics['timestamp']}] Metrics saved.")

        except Exception as error:
            print(f"Collection error: {error}")

        elapsed = time.monotonic() - start
        time.sleep(max(0, INTERVAL - elapsed))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCollector stopped.")