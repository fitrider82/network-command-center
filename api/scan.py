from fastapi import APIRouter, Depends

from agent.manual_scan_state import (
    queue_scan,
    get_status
)
from api.security import require_mutation_request

router = APIRouter()


@router.post(
    "/api/scan",
    status_code=202,
    dependencies=[Depends(require_mutation_request)]
)
def request_scan():
    return queue_scan()


@router.get("/api/scan/status")
def scan_status():
    return get_status()