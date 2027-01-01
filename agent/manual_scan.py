import signal

from agent.config import MANUAL_SCAN_TIMEOUT_SECONDS
from agent.monitor import collect_metrics

from agent.collector import (
    initialize_database as initialize_metrics,
    save_metrics
)

from agent.scanner import (
    initialize_database as initialize_devices,
    scan_network,
    save_devices
)

from agent.device_checks import run_single_pass

from agent.manual_scan_state import begin_scan, update_scan, worker_lock

# Long enough to outlast a discovery already started by the live monitor.
SCAN_LOCK_WAIT_SECONDS = 150


class ScanAborted(BaseException):
    """BaseException so a stage's error handling cannot swallow it."""


def collect_network_metrics(_report):
    initialize_metrics()
    save_metrics(collect_metrics())
    return "Network metrics saved"


def discover_devices(_report):
    initialize_devices()
    devices = scan_network(lock_wait_seconds=SCAN_LOCK_WAIT_SECONDS)
    save_devices(devices)

    print(f"Discovered {len(devices)} devices.", flush=True)
    return f"{len(devices)} devices discovered"


def check_devices(report):
    summary = run_single_pass(
        lambda done, total: report(f"{done} of {total}")
    )
    text = (
        f"{summary['responded']} of {summary['checked']} devices responded, "
        f"{summary['no_response']} did not reply to ping"
    )

    if summary["failed"]:
        raise RuntimeError(
            f"{summary['failed']} of {summary['checked']} devices could not "
            f"be checked: {summary['error']}"
        )

    return text


STAGES = (
    ("Collecting network metrics", collect_network_metrics),
    ("Discovering network devices", discover_devices),
    ("Checking monitored devices", check_devices),
)


def _run_stages(job_id):
    errors = []
    results = []
    total = len(STAGES)

    for step, (label, action) in enumerate(STAGES, start=1):
        def report(detail, step=step, label=label):
            update_scan(
                job_id, "running", f"{label} ({detail})",
                step=step, total_steps=total
            )

        update_scan(
            job_id, "running", label, step=step, total_steps=total
        )
        print(label, flush=True)

        try:
            results.append(action(report))

        except Exception as error:
            errors.append(f"{label}: {error}")
            print(f"{label}: {error}", flush=True)

    if not errors:
        status, message = "completed", "Manual scan completed"
    elif results:
        status, message = "completed_with_errors", "Scan finished with errors"
    else:
        status, message = "failed", "Manual scan failed"

    update_scan(job_id, status, message, results=results, errors=errors)


def _abort_on_signal(signum, _frame):
    if signum == signal.SIGALRM:
        raise ScanAborted(
            f"Scan exceeded its {MANUAL_SCAN_TIMEOUT_SECONDS}s time limit"
        )

    raise ScanAborted("Scan was stopped by the system")


def main():
    with worker_lock() as acquired:
        if not acquired:
            return

        job = begin_scan()

        if not job:
            return

        job_id = job["job_id"]
        previous_handlers = {
            signum: signal.signal(signum, _abort_on_signal)
            for signum in (signal.SIGALRM, signal.SIGTERM)
        }
        signal.alarm(MANUAL_SCAN_TIMEOUT_SECONDS)

        try:
            _run_stages(job_id)

        except ScanAborted as error:
            update_scan(job_id, "failed", str(error), errors=[str(error)])
            print(error, flush=True)

        except BaseException as error:
            update_scan(
                job_id, "failed", f"Scan crashed: {error}",
                errors=[str(error)]
            )
            raise

        finally:
            signal.alarm(0)
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)


if __name__ == "__main__":
    main()