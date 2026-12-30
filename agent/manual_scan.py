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

from agent.device_monitor import main as monitor_devices

from agent.manual_scan_state import begin_scan, update_scan


def collect_network_metrics():
    initialize_metrics()
    save_metrics(collect_metrics())


def discover_devices():
    initialize_devices()
    devices = scan_network()
    save_devices(devices)

    print(f"Discovered {len(devices)} devices.")


def main():
    job = begin_scan()

    if not job:
        return

    job_id = job["job_id"]
    errors = []

    stages = [
        ("Collecting network metrics", collect_network_metrics),
        ("Discovering network devices", discover_devices),
        ("Checking monitored devices", monitor_devices)
    ]

    for message, action in stages:
        update_scan(job_id, "running", message)

        try:
            action()

        except Exception as error:
            errors.append(f"{message}: {error}")
            print(error)

    if errors:
        update_scan(
            job_id,
            "completed_with_errors",
            "; ".join(errors)
        )

    else:
        update_scan(
            job_id,
            "completed",
            "Manual scan completed"
        )


if __name__ == "__main__":
    main()