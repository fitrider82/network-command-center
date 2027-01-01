import sqlite3
from contextlib import closing

from agent.config import DB_PATH


DEFAULT_POLLING_INTERVALS = {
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
}

CATEGORY_POLLING_GROUPS = {
    "Network": "Gateway / Router",
    "Gateway / Router": "Gateway / Router",
    "Internet Endpoint": "Internet Endpoint",
    "Access Point": "Access Point",
    "Server": "NAS / Server",
    "NAS": "NAS / Server",
    "NAS / Server": "NAS / Server",
    "Computer": "Computer",
    "Wired Camera": "Wired Camera",
    "Camera": "Wired Camera",
    "Battery Camera": "Battery Camera",
    "Mobile": "Mobile",
    "Smart Home": "Smart Home / IoT",
    "IoT": "Smart Home / IoT",
    "Smart Home / IoT": "Smart Home / IoT",
    "Printer": "Uncategorized / Other",
    "Media": "Uncategorized / Other",
    "Uncategorized": "Uncategorized / Other",
    "Other": "Uncategorized / Other",
    "Uncategorized / Other": "Uncategorized / Other",
}


def initialize_database(conn=None):
    if conn is None:
        with closing(sqlite3.connect(DB_PATH, timeout=10)) as connection:
            initialize_database(connection)
            connection.commit()
        return

    conn.execute("""
        CREATE TABLE IF NOT EXISTS polling_settings (
            category TEXT PRIMARY KEY,
            interval_seconds INTEGER NOT NULL CHECK (interval_seconds > 0)
        )
    """)
    conn.executemany("""
        INSERT OR IGNORE INTO polling_settings (
            category, interval_seconds
        ) VALUES (?, ?)
    """, DEFAULT_POLLING_INTERVALS.items())


def polling_group(category):
    return CATEGORY_POLLING_GROUPS.get(
        category,
        "Uncategorized / Other"
    )


def get_polling_intervals():
    try:
        with closing(sqlite3.connect(
            f"file:{DB_PATH}?mode=ro",
            uri=True,
            timeout=10
        )) as conn:
            stored = dict(conn.execute("""
                SELECT category, interval_seconds
                FROM polling_settings
            """))
    except sqlite3.OperationalError as error:
        if (
            "no such table" not in str(error)
            and "unable to open database file" not in str(error)
        ):
            raise
        stored = {}

    return {
        category: stored.get(category, default)
        for category, default in DEFAULT_POLLING_INTERVALS.items()
    }


def polling_interval(category, intervals=None):
    intervals = intervals or get_polling_intervals()
    return intervals[polling_group(category)]


def save_polling_intervals(intervals):
    unknown = set(intervals) - set(DEFAULT_POLLING_INTERVALS)
    missing = set(DEFAULT_POLLING_INTERVALS) - set(intervals)

    if unknown or missing:
        raise ValueError(
            "All polling categories must be supplied"
        )

    if any(
        not isinstance(value, int) or isinstance(value, bool) or value < 1
        or value > 86400
        for value in intervals.values()
    ):
        raise ValueError(
            "Polling intervals must be whole seconds from 1 to 86400"
        )

    with closing(sqlite3.connect(DB_PATH, timeout=10)) as conn:
        conn.execute("PRAGMA busy_timeout = 10000")
        initialize_database(conn)
        conn.executemany("""
            INSERT INTO polling_settings (
                category, interval_seconds
            ) VALUES (?, ?)
            ON CONFLICT(category) DO UPDATE SET
                interval_seconds = excluded.interval_seconds
        """, intervals.items())
        conn.commit()

    DB_PATH.chmod(0o600)
