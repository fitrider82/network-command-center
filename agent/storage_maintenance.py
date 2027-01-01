import argparse
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "data" / "metrics.db"
BUCKET = 300
RECENT = 900


def rollup(conn, table, columns, identity=None, weighted=False):
    fields = ["id", "timestamp"] + ([identity] if identity else []) + columns
    if weighted:
        fields.append("probe_count")

    order = (identity + ", " if identity else "") + "timestamp DESC, id DESC"
    groups = defaultdict(list)
    protected = set()
    counts = defaultdict(int)

    cutoff = (
        int(datetime.now(timezone.utc).timestamp()) - RECENT
    ) // BUCKET

    for row in conn.execute(
        f"SELECT {', '.join(fields)} FROM {table} ORDER BY {order}"
    ):
        key = row[identity] if identity else ""
        bucket = int(
            datetime.fromisoformat(row["timestamp"]).timestamp()
        ) // BUCKET

        group = (key, bucket)
        counts[key] += 1

        if counts[key] <= 3:
            protected.add(group)

        if bucket < cutoff:
            groups[group].append(row)

    removed = 0

    for group, rows in groups.items():
        if group in protected or len(rows) < 2:
            continue

        values = []

        for col in columns:
            valid = [
                (r[col], max(1, r["probe_count"]) if weighted else 1)
                for r in rows if r[col] is not None
            ]

            values.append(
                sum(v * w for v, w in valid) / sum(w for v, w in valid)
                if valid else None
            )

        assignments = [f"{col}=?" for col in columns]

        if weighted:
            assignments.append("probe_count=?")
            values.append(
                sum(max(1, r["probe_count"]) for r in rows)
            )

        conn.execute(
            f"UPDATE {table} SET {', '.join(assignments)} WHERE id=?",
            (*values, rows[0]["id"])
        )

        conn.executemany(
            f"DELETE FROM {table} WHERE id=?",
            [(r["id"],) for r in rows[1:]]
        )

        removed += len(rows) - 1

    return removed


def maintain(db, days=7, vacuum=False, backup=False):
    with closing(sqlite3.connect(db, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row

        if backup:
            dest = db.parent / "backups" / (
                f"pre-retention-{datetime.now():%Y%m%d-%H%M%S}.db"
            )

            dest.parent.mkdir(exist_ok=True)

            with closing(sqlite3.connect(dest)) as target:
                conn.backup(target)

            dest.chmod(0o600)
            print(f"Backup: {dest}")

        conn.execute("BEGIN IMMEDIATE")

        for table in ("metrics", "device_checks"):
            conn.execute(
                f"DELETE FROM {table} "
                "WHERE julianday(timestamp) < julianday('now', ?)",
                (f"-{days} days",)
            )

        a = rollup(
            conn, "metrics",
            ["gateway_ms", "cloudflare_ms", "google_ms", "dns_ms"]
        )

        b = rollup(
            conn, "device_checks",
            ["avg_ms", "packet_loss_pct"], "mac", True
        )

        conn.execute("""
            DELETE FROM incidents
            WHERE resolved_at IS NOT NULL
            AND julianday(resolved_at) < julianday('now', '-90 days')
        """)

        conn.commit()

        if vacuum:
            conn.execute("VACUUM")

        if a or b:
            print(f"Compacted {a} network rows and {b} device rows.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--backup", action="store_true")
    p.add_argument("--vacuum", action="store_true")
    args = p.parse_args()

    if args.days < 1:
        p.error("--days must be positive")

    maintain(DB, args.days, args.vacuum, args.backup)
