import sqlite3
import subprocess
from contextlib import closing
from fastapi import APIRouter, Depends, HTTPException

from agent.speed_monitor import (
    DB_PATH,
    run_speedtest,
    SpeedTestBusy
)
from api.security import require_mutation_request

router = APIRouter()


@router.get("/api/speedtest/history")
def speed_history():

    with closing(sqlite3.connect(
        f"file:{DB_PATH}?mode=ro",
        uri=True
    )) as conn:

        conn.row_factory = sqlite3.Row

        rows = conn.execute("""
            SELECT *
            FROM speed_tests
            ORDER BY id DESC
            LIMIT 60
        """).fetchall()

        return [
            dict(row)
            for row in reversed(rows)
        ]


@router.post(
    "/api/speedtest/run",
    dependencies=[Depends(require_mutation_request)]
)
def start_speedtest():

    try:
        return run_speedtest()

    except SpeedTestBusy as error:
        raise HTTPException(
            status_code=409,
            detail=str(error)
        )

    except subprocess.TimeoutExpired:
        raise HTTPException(
            status_code=504,
            detail="Speed test timed out"
        )

    except subprocess.CalledProcessError:
        raise HTTPException(
            status_code=502,
            detail="Speed test failed"
        )

    except FileNotFoundError:
        raise HTTPException(
            status_code=503,
            detail="Speedtest CLI is not installed"
        )
