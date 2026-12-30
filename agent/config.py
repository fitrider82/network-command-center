import ipaddress
import os
import re
import shlex
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"


def _load_environment(path):
    if not path.exists():
        return

    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        start=1
    ):
        line = raw_line.strip()

        if not line or line.startswith("#"):
            continue

        if line.startswith("export "):
            line = line[7:].lstrip()

        if "=" not in line:
            raise RuntimeError(
                f"Invalid environment file entry on line {line_number}"
            )

        key, raw_value = line.split("=", 1)
        key = key.strip()

        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise RuntimeError(
                f"Invalid environment variable name on line {line_number}"
            )

        try:
            tokens = shlex.split(raw_value, comments=True, posix=True)
        except ValueError as error:
            raise RuntimeError(
                f"Invalid environment file quoting on line {line_number}"
            ) from error

        if len(tokens) > 1:
            raise RuntimeError(
                f"Invalid environment file value on line {line_number}"
            )

        os.environ.setdefault(key, tokens[0] if tokens else "")


_load_environment(ENV_PATH)


def _path_from_environment(name, default):
    value = Path(os.getenv(name, default)).expanduser()
    return value if value.is_absolute() else PROJECT_ROOT / value


def get_network():
    value = os.getenv("NCCC_NETWORK_CIDR", "192.0.2.0/24")

    try:
        return ipaddress.ip_network(value, strict=False)
    except ValueError as error:
        raise RuntimeError("NCCC_NETWORK_CIDR is not a valid network") from error


DATA_DIR = _path_from_environment("NCCC_DATA_DIR", "data").resolve()
DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
DATA_DIR.chmod(0o700)

DB_PATH = DATA_DIR / "metrics.db"
NETWORK_INTERFACE = os.getenv("NCCC_NETWORK_INTERFACE", "eth0")
PRIMARY_PING_TARGET = os.getenv(
    "NCCC_PRIMARY_PING_TARGET",
    "example.com"
)
SECONDARY_PING_TARGET = os.getenv(
    "NCCC_SECONDARY_PING_TARGET",
    "example.net"
)
DNS_TEST_DOMAIN = os.getenv("NCCC_DNS_TEST_DOMAIN", "example.com")
ARP_SCAN_BINARY = os.getenv("NCCC_ARP_SCAN_BINARY", "/usr/bin/arp-scan")
SPEEDTEST_BINARY = os.getenv(
    "NCCC_SPEEDTEST_BINARY",
    "/usr/local/bin/speedtest"
)

try:
    COLLECTION_INTERVAL_SECONDS = int(
        os.getenv("NCCC_COLLECTION_INTERVAL_SECONDS", "60")
    )
except ValueError as error:
    raise RuntimeError(
        "NCCC_COLLECTION_INTERVAL_SECONDS must be an integer"
    ) from error

if COLLECTION_INTERVAL_SECONDS <= 0:
    raise RuntimeError(
        "NCCC_COLLECTION_INTERVAL_SECONDS must be greater than zero"
    )
