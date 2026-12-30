import fcntl
import json
import uuid
from datetime import datetime, timezone
from agent.config import DATA_DIR

REQUEST_FILE = DATA_DIR / "manual_scan.request"
STATUS_FILE = DATA_DIR / "manual_scan_status.json"
LOCK_FILE = DATA_DIR / "manual_scan.lock"

def timestamp():
    return datetime.now(timezone.utc).isoformat()


def get_status():
    if not STATUS_FILE.exists():
        return {"status": "idle"}

    return json.loads(STATUS_FILE.read_text())


def write_status(data):
    data["updated_at"] = timestamp()

    temporary = STATUS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(data))
    temporary.replace(STATUS_FILE)

    return data


def queue_scan():
    with LOCK_FILE.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        current = get_status()

        if current.get("status") in ("queued", "running"):
            age = (
                datetime.now(timezone.utc)
                - datetime.fromisoformat(current["updated_at"])
            ).total_seconds()

            if age < 1200:
                return current

        result = write_status({
            "job_id": str(uuid.uuid4()),
            "status": "queued",
            "message": "Scan requested"
        })

        REQUEST_FILE.touch()

        return result


def begin_scan():
    with LOCK_FILE.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        REQUEST_FILE.unlink(missing_ok=True)

        current = get_status()

        if current.get("status") != "queued":
            return None

        return write_status({
            **current,
            "status": "running",
            "message": "Starting manual scan"
        })


def update_scan(job_id, status, message):
    with LOCK_FILE.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        current = get_status()

        if current.get("job_id") != job_id:
            return

        return write_status({
            **current,
            "status": status,
            "message": message
        })