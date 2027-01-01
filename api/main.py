import os
import ipaddress
import sqlite3
import json
import asyncio
from contextlib import closing
from datetime import datetime, timezone
from typing import Literal
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from agent.config import DB_PATH
from agent.live_state import read_live_state
from agent.polling import (
    DEFAULT_POLLING_INTERVALS,
    get_polling_intervals,
    polling_interval,
    save_polling_intervals,
)
from api.security import (
    authenticate_admin,
    clear_session_cookie,
    require_admin,
    require_homarr_read,
    require_mutation_request,
    set_session_cookie,
)

app = FastAPI(
    title="Command Center API",
    version="1.4.0"
)


class DeviceUpdate(BaseModel):
    name: str = Field(max_length=80)

    category: Literal[
        "Uncategorized",
        "Network",
        "Gateway / Router",
        "Internet Endpoint",
        "Access Point",
        "Computer",
        "Mobile",
        "NAS",
        "NAS / Server",
        "Server",
        "Smart Home",
        "IoT",
        "Smart Home / IoT",
        "Wired Camera",
        "Camera",
        "Battery Camera",
        "Printer",
        "Media",
        "Other"
    ]


class MonitoringUpdate(BaseModel):
    enabled: bool


class PollingSettingsUpdate(BaseModel):
    intervals: dict[str, int]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


def query_database(sql, params=()):
    with closing(sqlite3.connect(
        f"file:{DB_PATH}?mode=ro",
        uri=True
    )) as conn:

        conn.row_factory = sqlite3.Row

        return [
            dict(row)
            for row in conn.execute(sql, params).fetchall()
        ]


def unavailable_live_state():
    return {
        "version": 1,
        "generated_at": None,
        "health": "unavailable",
        "errors": [],
        "devices": []
    }


def monitoring_snapshot():
    """Live state plus freshness judged by this machine's clock."""
    try:
        state = read_live_state() or unavailable_live_state()
    except (OSError, ValueError, RuntimeError) as error:
        state = unavailable_live_state()
        state["errors"] = [f"Cannot read live monitoring state: {error}"]

    now = datetime.now(timezone.utc)
    generated_at = state.get("generated_at")
    stale = (
        generated_at is None
        or (now - datetime.fromisoformat(generated_at)).total_seconds()
        > state.get("stale_after_seconds", 9)
    )

    if stale:
        state["health"] = "offline"
        state["errors"] = [
            *state.get("errors", []),
            (
                "The live monitor is not publishing measurements. Check: "
                "systemctl status command-center-device-monitor.service"
            )
        ]

    return {**state, "stale": stale, "server_time": now.isoformat()}


def live_device_index():
    return {
        device["mac"]: device
        for device in monitoring_snapshot()["devices"]
    }


def merge_live_devices(rows):
    live_devices = live_device_index()
    intervals = get_polling_intervals()

    for row in rows:
        live = live_devices.get(row["mac"])
        if live:
            row.update(live)
        else:
            row.update({
                "status": (
                    "not_monitored"
                    if not row["monitor_enabled"]
                    else "unknown"
                ),
                "evidence": None
            })

        row["last_checked"] = row.get("last_checked")
        row["latency_ms"] = row.get("latency_ms")
        row["poll_interval_seconds"] = polling_interval(
            row["category"],
            intervals
        )
        row["stale_after_seconds"] = row["poll_interval_seconds"] * 3
        row["live_status"] = row["status"]
        row["icmp_reachable"] = int(
            row["status"] == "reachable"
            and row.get("evidence") == "icmp"
        )

    return rows


@app.get("/api/health")
def health():
    rows = query_database(
        "SELECT COUNT(*) AS count FROM metrics"
    )

    return {
        "status": "online",
        "records": rows[0]["count"]
    }


def secure_session_cookie(request: Request):
    if request.url.scheme != "http" or request.client is None:
        return True
    try:
        return ipaddress.ip_address(request.client.host) not in ipaddress.ip_network(os.getenv("NCCC_HTTP_COOKIE_SUBNET", ""))
    except ValueError:
        return True


@app.get("/api/auth/session")
def auth_session(response: Response, _admin=Depends(require_admin)):
    response.headers["Cache-Control"] = "no-store"
    return {
        "authenticated": True,
        "username": _admin
    }


@app.post(
    "/api/auth/login",
    dependencies=[Depends(require_mutation_request)]
)
def auth_login(credentials: LoginRequest, response: Response, request: Request):
    username = authenticate_admin(
        credentials.username,
        credentials.password
    )
    set_session_cookie(response, username, secure=secure_session_cookie(request))
    response.headers["Cache-Control"] = "no-store"
    return {
        "authenticated": True,
        "username": username
    }


@app.post(
    "/api/auth/logout",
    dependencies=[Depends(require_mutation_request)]
)
def auth_logout(response: Response, request: Request):
    clear_session_cookie(response, secure=secure_session_cookie(request))
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": False}


@app.get("/api/latest", dependencies=[Depends(require_homarr_read)])
def latest():
    rows = query_database("""
        SELECT payload
        FROM metrics
        ORDER BY id DESC
        LIMIT 1
    """)

    if not rows:
        raise HTTPException(
            status_code=404,
            detail="No metrics available"
        )

    payload = json.loads(rows[0]["payload"])

    if "primary" not in payload and "cloudflare" in payload:
        payload["primary"] = payload["cloudflare"]

    if "secondary" not in payload and "google" in payload:
        payload["secondary"] = payload["google"]

    return payload


@app.get("/api/history")
def history(
    _admin=Depends(require_admin),
    limit: int = Query(default=60, ge=1, le=1440)
):
    rows = query_database("""
        SELECT
            timestamp,
            gateway_ms,
            cloudflare_ms AS primary_ms,
            google_ms AS secondary_ms,
            dns_ms
        FROM metrics
        ORDER BY id DESC
        LIMIT ?
    """, (limit,))

    return list(reversed(rows))


@app.get("/api/devices", dependencies=[Depends(require_homarr_read)])
def devices():
    rows = query_database("""
        SELECT
            d.mac,
            d.ip,
            d.manufacturer,
            d.name,
            d.category,
            d.first_seen,
            d.last_seen,
            d.monitor_enabled,

            dc.timestamp AS last_checked,
            dc.ip AS checked_ip,
            dc.reachable AS icmp_reachable,
            dc.avg_ms AS latency_ms,
            dc.packet_loss_pct,
            dc.error AS check_error

        FROM devices d

        LEFT JOIN device_checks dc
            ON dc.id = (
                SELECT id
                FROM device_checks
                WHERE mac = d.mac
                ORDER BY timestamp DESC
                LIMIT 1
            )

        ORDER BY d.last_seen DESC
    """)
    return merge_live_devices(rows)


@app.get("/api/monitoring", dependencies=[Depends(require_admin)])
def monitoring():
    return monitoring_snapshot()


@app.get("/api/settings/polling", dependencies=[Depends(require_admin)])
def polling_settings():
    return {
        "defaults": DEFAULT_POLLING_INTERVALS,
        "intervals": get_polling_intervals()
    }


@app.patch(
    "/api/settings/polling",
    dependencies=[
        Depends(require_admin),
        Depends(require_mutation_request)
    ]
)
def update_polling_settings(update: PollingSettingsUpdate):
    try:
        save_polling_intervals(update.intervals)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    return {
        "defaults": DEFAULT_POLLING_INTERVALS,
        "intervals": get_polling_intervals()
    }


def server_sent_event(name, data):
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def monitoring_events(request: Request):
    last_sent = None
    yield "retry: 3000\n\n"

    while not await request.is_disconnected():
        state = monitoring_snapshot()
        version = (state.get("generated_at"), state["stale"])

        if version != last_sent:
            last_sent = version
            yield server_sent_event("monitoring", state)
        else:
            # A named event, unlike an SSE comment, is visible to the browser's
            # connection watchdog.
            yield server_sent_event(
                "heartbeat", {"server_time": state["server_time"]}
            )

        await asyncio.sleep(1)


@app.get("/api/events", dependencies=[Depends(require_admin)])
def events(request: Request):
    return StreamingResponse(
        monitoring_events(request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


@app.patch(
    "/api/devices/{mac}",
    dependencies=[
        Depends(require_admin),
        Depends(require_mutation_request)
    ]
)
def update_device(mac: str, update: DeviceUpdate):

    with closing(sqlite3.connect(
        DB_PATH,
        timeout=10
    )) as conn:

        cursor = conn.execute("""
            UPDATE devices
            SET name = ?, category = ?
            WHERE mac = ?
        """, (
            update.name.strip(),
            update.category,
            mac.lower()
        ))

        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="Device not found"
            )

        conn.commit()

    return {
        "status": "updated",
        "mac": mac.lower(),
        "name": update.name.strip(),
        "category": update.category,
        "poll_interval_seconds": polling_interval(update.category)
    }


@app.patch(
    "/api/devices/{mac}/monitoring",
    dependencies=[
        Depends(require_admin),
        Depends(require_mutation_request)
    ]
)
def update_monitoring(
    mac: str,
    update: MonitoringUpdate
):

    with closing(sqlite3.connect(
        DB_PATH,
        timeout=10
    )) as conn:

        cursor = conn.execute("""
            UPDATE devices
            SET monitor_enabled = ?
            WHERE mac = ?
        """, (
            int(update.enabled),
            mac.lower()
        ))

        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="Device not found"
            )

        conn.commit()

    return {
        "status": "updated",
        "mac": mac.lower(),
        "monitor_enabled": update.enabled
    }


@app.get("/api/devices/{mac}/history")
def device_history(
    mac: str,
    _admin=Depends(require_admin),
    limit: int = Query(default=60, ge=1, le=1440)
):

    check_columns = {
        row["name"]
        for row in query_database("PRAGMA table_info(device_checks)")
    }
    aggregate_fields = (
        ", dc.status, dc.evidence, dc.probe_count"
        if {"status", "evidence", "probe_count"} <= check_columns
        else ""
    )

    rows = query_database(f"""
        SELECT
            COALESCE(
                NULLIF(d.name, ''),
                'Unnamed'
            ) AS device_name,

            dc.mac,
            dc.ip,
            dc.timestamp,
            dc.reachable,
            dc.avg_ms,
            dc.packet_loss_pct,
            dc.error
            {aggregate_fields}

        FROM device_checks dc

        LEFT JOIN devices d
            ON dc.mac = d.mac

        WHERE dc.mac = ?

        ORDER BY dc.timestamp DESC

        LIMIT ?
    """, (mac.lower(), limit))

    return list(reversed(rows))

from api.scan import router as scan_router
app.include_router(
    scan_router,
    dependencies=[Depends(require_admin)]
)


from api.speedtest import router as speed_router
app.include_router(
    speed_router,
    dependencies=[Depends(require_admin)]
)
