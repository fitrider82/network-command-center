# Network Command Center

Network Command Center is a self-hosted Raspberry Pi dashboard for monitoring
local network health, discovering LAN devices, running controlled network
checks, recording performance history, and evaluating connectivity incidents.

The repository is safe to use as a public codebase, but its runtime database
contains private network information and must remain local.

## Features

- Physical, network, and application-layer health metrics
- Configurable primary, secondary, gateway, and DNS probes
- ARP-based LAN discovery and device classification every 30 seconds
- Bounded, concurrent single-packet live device probes every 3 seconds
- Authenticated Server-Sent Events with automatic reconnect and polling fallback
- Fresh ARP evidence, three-probe failure hysteresis, and live stale-data health
- Per-device latency history aggregated from live probes every 60 seconds
- Incident detection for repeated gateway, internet, DNS, and device failures
- On-demand network scans and speed tests
- Configurable category-based device and internet endpoint polling intervals
- A Settings page for persisting category polling profiles without a restart
- SQLite-backed history with responsive React visualizations
- Fail-closed administrator authentication and protected mutation endpoints

## Sanitized Demo

All documentation examples use fictional device names and the reserved
documentation network `192.0.2.0/24`.

![Sanitized overview preview](docs/images/overview-demo.svg)

![Sanitized device preview](docs/images/devices-demo.svg)

## Architecture

```mermaid
flowchart LR
    Collector[Metrics Collector] --> DB[(Local SQLite History)]
    Monitor[Independent Monitor Service] --> Live[Private Atomic Live Snapshot]
    Monitor -->|60-second aggregates| DB
    Monitor -->|Independent 30-second discovery| DB
    Incident[Incident Evaluator] --> DB
    Speed[Speed Test Worker] --> DB
    API[FastAPI Service] --> DB
    API --> Live
    Browser[React Dashboard] -->|Authenticated HTTP + SSE| API
```

| Component | Responsibility |
|---|---|
| `agent/` | Metrics collection, discovery, monitoring, speed tests, and incidents |
| `api/` | Authenticated read and control endpoints over FastAPI |
| `dashboard/` | React and Vite single-page dashboard |
| `data/` | Ignored local database, queues, locks, and status files |

## Technology Stack

- Python, FastAPI, and Uvicorn
- SQLite
- Linux `ip`, `ping`, `arp-scan`, and Ookla Speedtest CLI
- React, React Router, Recharts, and Vite
- ESLint

## Security Model

- All sensitive API routes require an authenticated 30-day session cookie.
- Sign-in uses a mobile-friendly form suitable for iOS Password AutoFill.
- Session cookies are host-only, HTTPS-only, HTTP-only, and `SameSite=Strict`.
- `/api/health` is intentionally limited to a liveness response and record count.
- SSE at `/api/events` uses the same fail-closed administrator authentication.
- Every state-changing request requires the custom
  `X-Command-Center-Request: 1` header.
- The API should bind to `127.0.0.1` and sit behind HTTPS plus an
  access-controlled reverse proxy.
- Do not expose the API directly to the internet.
- Runtime inventory, database contents, live snapshots, credentials, status files, logs, and
  local service configuration are excluded by `.gitignore`.

Session login must be transported over TLS. The API sets `Secure` cookies;
plain HTTP development must not be used to test login persistence.

## Raspberry Pi Installation

### 1. Install system packages

```bash
sudo apt update
sudo apt install -y python3 python3-venv nodejs npm iputils-ping arp-scan
```

Install an officially licensed Speedtest CLI separately if speed tests are
required. Confirm its executable path before configuration.

### 2. Install the application

```bash
sudo mkdir -p /opt/network-command-center
sudo chown "$USER":"$USER" /opt/network-command-center
git clone <repository-url> /opt/network-command-center
cd /opt/network-command-center

python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

cd dashboard
npm ci
npm run build
cd ..
```

### 3. Configure the environment

```bash
cp .env.example .env
chmod 600 .env
```

Replace the documented placeholders. At minimum, configure:

- `NCCC_NETWORK_INTERFACE`
- `NCCC_NETWORK_CIDR`
- `NCCC_PRIMARY_PING_TARGET`
- `NCCC_SECONDARY_PING_TARGET`
- `NCCC_DNS_TEST_DOMAIN`
- `NCCC_ADMIN_USERNAME`
- `NCCC_ADMIN_PASSWORD`
- `NCCC_SESSION_SECRET`
- executable paths used by the installed tools

Live monitoring defaults are tuned for a small Raspberry Pi LAN:

- `NCCC_MONITOR_INTERVAL_SECONDS=3`
- `NCCC_MONITOR_PROBE_TIMEOUT_SECONDS=1`
- `NCCC_MONITOR_MAX_CONCURRENCY=32`
- `NCCC_MONITOR_FAILURE_THRESHOLD=3`
- `NCCC_DISCOVERY_INTERVAL_SECONDS=30`
- `NCCC_HISTORY_AGGREGATION_SECONDS=60`

Concurrency is bounded by `NCCC_MONITOR_MAX_CONCURRENCY`; increase it only
after measuring subprocess and CPU pressure on the target Pi. A probe cycle
never overlaps the next cycle.

Generate unique long values for the password and session secret rather than
using personal or reused values. Changing either invalidates existing sessions.
Never commit `.env`.

### 4. Initialize runtime data

```bash
.venv/bin/python -m agent.scanner
.venv/bin/python -m agent.collector
```

The collector runs continuously. Stop it after verifying collection when
using a process supervisor. Runtime files are created under the ignored
`data/` directory.

Discovery runs `sudo -n arp-scan`, so the service account needs exactly that
one command, for your interface, without a password (edit with `visudo`):

```text
<service-user> ALL=(root) NOPASSWD: /usr/sbin/arp-scan --interface\=eth0 --localnet
```

Set `NCCC_ARP_SCAN_BINARY` to the same path. Do not grant unrestricted
passwordless sudo. Without a correct `NCCC_NETWORK_CIDR`, devices are reported
as "outside NCCC_NETWORK_CIDR" and are not probed.

### 5. Start the API

```bash
.venv/bin/python -m uvicorn api.main:app \
  --host 127.0.0.1 \
  --port 8000
```

For the development dashboard:

```bash
cd dashboard
npm run dev -- --host 127.0.0.1
```

The Vite development proxy forwards `/api` requests to the loopback API.

For production, serve the generated `dashboard/dist` files with Nginx or
another hardened web server, proxy `/api` to `127.0.0.1:8000`, require HTTPS,
and restrict access to trusted administrators.

## Raspberry Pi Services

[`deploy/install.sh`](deploy/install.sh) renders the units in
[`deploy/systemd/`](deploy/systemd) for the current checkout and its owner (or
the user given as an argument), then enables and restarts them. Create `.env`
first, and run it again after pulling new code:

```bash
cd dashboard && npm ci && npm run build && cd ..
sudo sh deploy/install.sh
```

Then copy `dashboard/dist/` to your web server's document root.

| Unit | Runs |
|---|---|
| `command-center-api.service` | API and SSE stream |
| `command-center.service` | Metrics collector |
| `command-center-device-monitor.service` | Continuous live monitoring |
| `command-center-manual-scan.path` | One manual scan when the API requests it |
| `command-center-scan.timer` | Fallback discovery every 5 minutes |
| `command-center-incidents.timer` | Incident evaluation every minute |

Every unit starts Python with `-m` from the checkout. Running `agent/*.py` by
path fails to import the `agent` package.

Live probe state is written atomically to the private
`data/live-monitor.json` snapshot and is not stored per probe in SQLite.
Only one aggregate row per monitored device is committed every 60 seconds by
default. The browser receives changed snapshots over SSE. If the stream fails
it reconnects, and polls every monitoring interval until it does.

A manual scan collects metrics, discovers devices and checks each monitored
device once, without pausing the live monitor. It is limited to
`NCCC_MANUAL_SCAN_TIMEOUT_SECONDS` (default 240; the unit's own limit is 300).
A job whose worker died or never started is marked failed automatically.

### Troubleshooting

```bash
systemctl status 'command-center*'
journalctl -u command-center-device-monitor -u command-center-manual-scan
```

The dashboard sidebar lists monitor, discovery and probe errors.

## Local Development

```bash
cp .env.example .env
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover

cd dashboard
npm ci
npm run lint
npm run build
```

## Privacy and Data Handling

The SQLite database stores interface addresses, MAC addresses, device labels,
neighbor data, historical presence, latency, incidents, and speed-test server
names. Treat it as private. Do not attach the database, logs, generated status
files, screenshots of a real deployment, or shell transcripts to public issues.

Use the fictional examples in `examples/` for demonstrations and documentation.
See [SECURITY-AUDIT.md](SECURITY-AUDIT.md) for the audit findings and
remediation status.

## Publication Checklist

Before publishing or opening the first pull request:

```bash
git status --ignored
git check-ignore -v data/metrics.db .env
git diff --cached
```

Inspect the output without copying secret values into tickets or logs. Confirm
that no runtime database, local configuration, generated output, or real
dashboard screenshot is staged.

The repository has not been pushed as part of this preparation.

## Storage and Data Retention

- Full-resolution measurements retained for at least 15 minutes.
- Five-minute historical aggregates retained for 7 days.
- Resolved incidents retained for 90 days.
- Automatic SQLite maintenance every 5 minutes.
- Live polling and incident detection remain unchanged.
- Routine successful collection logging is disabled.

Local HTTP authentication requires an explicitly configured NCCC_HTTP_COOKIE_SUBNET environment variable. HTTPS is recommended and secure cookies are enabled by default.
