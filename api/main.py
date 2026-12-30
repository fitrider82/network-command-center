import sqlite3
import json
from contextlib import closing
from typing import Literal
from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from agent.config import DB_PATH
from api.security import require_admin, require_mutation_request

app = FastAPI(
    title="Command Center API",
    version="1.3.0"
)


class DeviceUpdate(BaseModel):
    name: str = Field(max_length=80)

    category: Literal[
        "Uncategorized",
        "Network",
        "Computer",
        "Mobile",
        "Server",
        "Smart Home",
        "Camera",
        "Printer",
        "Media",
        "Other"
    ]


class MonitoringUpdate(BaseModel):
    enabled: bool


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


@app.get("/api/health")
def health():
    rows = query_database(
        "SELECT COUNT(*) AS count FROM metrics"
    )

    return {
        "status": "online",
        "records": rows[0]["count"]
    }


@app.get("/api/latest", dependencies=[Depends(require_admin)])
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


@app.get("/api/devices", dependencies=[Depends(require_admin)])
def devices():
    return query_database("""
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
        "category": update.category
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

    rows = query_database("""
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
