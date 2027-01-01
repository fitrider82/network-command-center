"""Single-pass device checks. Nothing in this module loops or sleeps."""
import ipaddress
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing

from agent.config import (
    DB_PATH,
    MONITOR_MAX_CONCURRENCY,
    MONITOR_PROBE_TIMEOUT_SECONDS,
    get_network,
)
from agent.monitor import ping_once


def get_devices():
    with closing(sqlite3.connect(DB_PATH, timeout=10)) as conn:
        conn.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in conn.execute("""
                SELECT mac, ip, manufacturer, name, category,
                       first_seen, last_seen, monitor_enabled
                FROM devices
                ORDER BY last_seen DESC
            """)
        ]


def probe_address(ip, network):
    """Probe one device. A result with an "error" means no measurement."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return {"reachable": False, "error": "Invalid device address"}

    if address not in network:
        return {
            "reachable": False,
            "error": "Address is outside NCCC_NETWORK_CIDR",
        }

    return ping_once(ip, MONITOR_PROBE_TIMEOUT_SECONDS)


def run_single_pass(on_progress=None):
    """Probe every enabled device once and return a summary."""
    devices = [item for item in get_devices() if item["monitor_enabled"]]
    network = get_network()
    summary = {
        "checked": len(devices),
        "responded": 0,
        "no_response": 0,
        "failed": 0,
        "error": None,
    }
    pool = ThreadPoolExecutor(max_workers=MONITOR_MAX_CONCURRENCY)

    try:
        futures = [
            pool.submit(probe_address, device["ip"], network)
            for device in devices
        ]

        for done, future in enumerate(as_completed(futures), start=1):
            result = future.result()

            if result.get("error"):
                summary["failed"] += 1
                summary["error"] = result["error"]
            elif result["reachable"]:
                summary["responded"] += 1
            else:
                summary["no_response"] += 1

            if on_progress:
                on_progress(done, len(devices))
    finally:
        pool.shutdown(cancel_futures=True)

    return summary
