# Network Command Center

Network Command Center is a self-hosted Raspberry Pi dashboard for monitoring
local network health, discovering LAN devices, running controlled network
checks, recording performance history, and evaluating connectivity incidents.

The repository is safe to use as a public codebase, but its runtime database
contains private network information and must remain local.

## Features

- Physical, network, and application-layer health metrics
- Configurable primary, secondary, gateway, and DNS probes
- ARP-based LAN discovery and device classification
- Per-device latency history and configurable monitoring
- Incident detection for repeated gateway, internet, DNS, and device failures
- On-demand network scans and speed tests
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
    Collector[Metrics Collector] --> DB[(Local SQLite Database)]
    Scanner[Network Scanner] --> DB
    Monitor[Device Monitor] --> DB
    Incident[Incident Evaluator] --> DB
    Speed[Speed Test Worker] --> DB
    API[FastAPI Service] --> DB
    Browser[React Dashboard] -->|Authenticated HTTP| API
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

- All sensitive API routes require HTTP Basic administrator credentials.
- `/api/health` is intentionally limited to a liveness response and record count.
- Every state-changing request requires the custom
  `X-Command-Center-Request: 1` header.
- The API should bind to `127.0.0.1` and sit behind HTTPS plus an
  access-controlled reverse proxy.
- Do not expose the API directly to the internet.
- Runtime inventory, database contents, credentials, status files, logs, and
  local service configuration are excluded by `.gitignore`.

Basic authentication must be transported over TLS outside local development.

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
- executable paths used by the installed tools

Generate a unique long password rather than using a personal or reused
password. Never commit `.env`.

### 4. Initialize runtime data

```bash
.venv/bin/python -m agent.scanner
.venv/bin/python -m agent.collector
```

The collector runs continuously. Stop it after verifying collection when
using a process supervisor. Runtime files are created under the ignored
`data/` directory.

`arp-scan` normally requires elevated privileges. Grant the service account
only the exact approved command needed for discovery; do not grant unrestricted
passwordless sudo.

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

Run the API and collector as dedicated non-login service accounts through
systemd, `EnvironmentFile=/opt/network-command-center/.env`, and a hardened
working directory. A timer may run the manual-scan worker:

```bash
.venv/bin/python -m agent.manual_scan
```

The API queues a manual scan; the worker performs collection, discovery, and
selected-device checks. Keep the worker separate from the web process so a
network operation cannot be triggered directly by the HTTP server's privileges.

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
