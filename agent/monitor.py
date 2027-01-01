import subprocess
import re
import json
import socket
import time
import os
from pathlib import Path
from datetime import datetime, timezone

from agent.config import (
    DNS_TEST_DOMAIN,
    NETWORK_INTERFACE,
    PRIMARY_PING_TARGET,
    SECONDARY_PING_TARGET
)


def ip_command(*args):
    output = subprocess.check_output(
        ["ip", "-j", *args],
        text=True
    )
    return json.loads(output)


def read_interface_property(name):
    path = Path(f"/sys/class/net/{NETWORK_INTERFACE}/{name}")

    try:
        return path.read_text().strip()
    except OSError:
        return None


# OSI Layers 1 and 2
def ethernet_info():
    return {
        "interface": NETWORK_INTERFACE,
        "speed_mbps": read_interface_property("speed"),
        "duplex": read_interface_property("duplex"),
        "status": read_interface_property("operstate"),
        "mac_address": read_interface_property("address")
    }


# OSI Layer 3
def network_info():
    interfaces = ip_command(
        "-4", "addr", "show", "dev", NETWORK_INTERFACE
    )
    routes = ip_command(
        "route", "show", "default", "dev", NETWORK_INTERFACE
    )

    addresses = [
        {
            "address": addr["local"],
            "prefix": addr["prefixlen"]
        }
        for interface in interfaces
        for addr in interface.get("addr_info", [])
    ]

    return {
        "ipv4": addresses,
        "gateway": routes[0].get("gateway") if routes else None
    }


# OSI Layers 2 and 3
def discover_neighbors():
    entries = ip_command(
        "neigh", "show", "dev", NETWORK_INTERFACE
    )

    return [
        {
            "ip": entry.get("dst"),
            "mac": entry.get("lladdr"),
            "state": entry.get("state")
        }
        for entry in entries
    ]


# OSI Layer 3
def ping(host):
    if not host:
        return {"reachable": False, "error": "No target"}

    try:
        result = subprocess.run(
            ["ping", "-n", "-c", "5", "-W", "2", host],
            capture_output=True,
            text=True,
            timeout=20,
            env={**os.environ, "LC_ALL": "C"}
        )
    except subprocess.TimeoutExpired:
        return {
            "host": host,
            "reachable": False,
            "error": "Timeout"
        }
    except OSError as error:
        return {
            "host": host,
            "reachable": False,
            "packet_loss_pct": 100.0,
            "error": f"Probe execution failed: {error}"
        }

    output = result.stdout

    loss = re.search(
        r"(\d+(?:\.\d+)?)% packet loss", output
    )

    rtt = re.search(
        r"= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms",
        output
    )

    return {
        "host": host,
        "reachable": rtt is not None,
        "packet_loss_pct": float(loss.group(1)) if loss else None,
        "min_ms": float(rtt.group(1)) if rtt else None,
        "avg_ms": float(rtt.group(2)) if rtt else None,
        "max_ms": float(rtt.group(3)) if rtt else None,
        "rtt_deviation_ms": float(rtt.group(4)) if rtt else None
    }


def ping_once(host, timeout_seconds=1):
    if not host:
        return {
            "host": host,
            "reachable": False,
            "error": "No target"
        }

    try:
        result = subprocess.run(
            [
                "ping",
                "-n",
                "-c", "1",
                "-W", str(timeout_seconds),
                host
            ],
            capture_output=True,
            text=True,
            timeout=timeout_seconds + 2,
            env={**os.environ, "LC_ALL": "C"}
        )
    except subprocess.TimeoutExpired:
        return {
            "host": host,
            "reachable": False,
            "packet_loss_pct": 100.0,
            "error": "Timeout"
        }
    except OSError as error:
        return {
            "host": host,
            "reachable": False,
            "packet_loss_pct": 100.0,
            "error": f"Probe execution failed: {error}"
        }

    # Exit status 1 is an ordinary missing reply, not a failed measurement.
    if result.returncode not in (0, 1):
        reason = result.stderr.strip() or f"exit status {result.returncode}"
        return {
            "host": host,
            "reachable": False,
            "error": f"Probe execution failed: {reason}"
        }

    rtt = re.search(
        r"time[=<]([\d.]+) ms",
        result.stdout
    )
    reachable = result.returncode == 0 and rtt is not None

    return {
        "host": host,
        "reachable": reachable,
        "packet_loss_pct": 0.0 if reachable else 100.0,
        "avg_ms": float(rtt.group(1)) if rtt else None,
        "error": None
    }


# OSI Layer 7
def dns_test(domain):
    start = time.perf_counter()

    try:
        ip = socket.gethostbyname(domain)

        return {
            "domain": domain,
            "resolved": True,
            "ip": ip,
            "resolution_ms": round(
                (time.perf_counter() - start) * 1000, 2
            )
        }

    except socket.gaierror:
        return {
            "domain": domain,
            "resolved": False
        }


def collect_metrics():
    network = network_info()

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "hostname": socket.gethostname(),
        "ethernet": ethernet_info(),
        "network": network,
        "neighbors": discover_neighbors(),
        "gateway": ping(network["gateway"]),
        "primary": ping(PRIMARY_PING_TARGET),
        "secondary": ping(SECONDARY_PING_TARGET),
        "dns": dns_test(DNS_TEST_DOMAIN)
    }


if __name__ == "__main__":
    print(json.dumps(collect_metrics(), indent=4))
