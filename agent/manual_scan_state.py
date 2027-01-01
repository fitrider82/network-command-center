import fcntl
import json
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from agent.config import DATA_DIR, MANUAL_SCAN_TIMEOUT_SECONDS

REQUEST_FILE = DATA_DIR / "manual_scan.request"
STATUS_FILE = DATA_DIR / "manual_scan_status.json"
LOCK_FILE = DATA_DIR / "manual_scan.lock"
WORKER_LOCK_FILE = DATA_DIR / "manual_scan_worker.lock"

ACTIVE_STATUSES = ("queued", "running")
QUEUE_TIMEOUT_SECONDS = 30
# The worker enforces its own limit first; this catches one too hung to do so.
HUNG_GRACE_SECONDS = 30


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def _age_seconds(value):
    return (
        datetime.now(timezone.utc) - datetime.fromisoformat(value)
    ).total_seconds()


@contextmanager
def _state_lock():
    with LOCK_FILE.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _read_status():
    if not STATUS_FILE.exists():
        return {"status": "idle"}

    return json.loads(STATUS_FILE.read_text())


def write_status(data):
    data["updated_at"] = timestamp()

    temporary = STATUS_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(data))
    temporary.replace(STATUS_FILE)

    return data


def _worker_alive():
    with WORKER_LOCK_FILE.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True

    return False


def _recover_abandoned(current):
    """Fail an active job that can no longer finish. Needs the state lock."""
    status = current.get("status")

    if status not in ACTIVE_STATUSES:
        return current

    alive = _worker_alive()

    if status == "running" and not alive:
        reason = (
            "The scan worker stopped before finishing. Check: "
            "journalctl -u command-center-manual-scan.service"
        )
    elif status == "running" and _age_seconds(
        current.get("started_at", current["updated_at"])
    ) > MANUAL_SCAN_TIMEOUT_SECONDS + HUNG_GRACE_SECONDS:
        reason = (
            "The scan exceeded its time limit. Run: sudo systemctl stop "
            "command-center-manual-scan.service"
        )
    elif (
        status == "queued"
        and not alive
        and _age_seconds(current["updated_at"]) > QUEUE_TIMEOUT_SECONDS
    ):
        reason = (
            "The scan worker never started. Check: systemctl status "
            "command-center-manual-scan.path command-center-manual-scan.service"
        )
    else:
        return current

    REQUEST_FILE.unlink(missing_ok=True)

    return write_status({
        **current,
        "status": "failed",
        "message": reason,
        "finished_at": timestamp()
    })


def get_status():
    with _state_lock():
        return _recover_abandoned(_read_status())


def queue_scan():
    with _state_lock():
        current = _recover_abandoned(_read_status())

        if current.get("status") in ACTIVE_STATUSES:
            return current

        result = write_status({
            "job_id": str(uuid.uuid4()),
            "status": "queued",
            "message": "Waiting for the scan worker to start"
        })

        REQUEST_FILE.touch()

        return result


@contextmanager
def worker_lock():
    """Held for the worker's lifetime. Yields False if another one is active."""
    with WORKER_LOCK_FILE.open("a") as lock:
        with _state_lock():
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except BlockingIOError:
                acquired = False

        yield acquired


def begin_scan():
    with _state_lock():
        REQUEST_FILE.unlink(missing_ok=True)

        current = _read_status()

        if current.get("status") != "queued":
            return None

        return write_status({
            **current,
            "status": "running",
            "message": "Starting manual scan",
            "started_at": timestamp()
        })


def update_scan(job_id, status, message, **details):
    with _state_lock():
        current = _read_status()

        # A job already marked failed must not be revived by a late worker.
        if (
            current.get("job_id") != job_id
            or current.get("status") != "running"
        ):
            return None

        if status != "running":
            details["finished_at"] = timestamp()

        return write_status({
            **current,
            **details,
            "status": status,
            "message": message
        })