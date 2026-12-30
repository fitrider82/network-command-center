import os
import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials


basic_security = HTTPBasic(auto_error=False)


def require_admin(
    credentials: Annotated[
        HTTPBasicCredentials | None,
        Depends(basic_security)
    ]
):
    username = os.getenv("NCCC_ADMIN_USERNAME")
    password = os.getenv("NCCC_ADMIN_PASSWORD")

    if not username or not password:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Administrator authentication is not configured",
            headers={"WWW-Authenticate": "Basic"}
        )

    valid_username = (
        credentials is not None
        and secrets.compare_digest(credentials.username, username)
    )
    valid_password = (
        credentials is not None
        and secrets.compare_digest(credentials.password, password)
    )

    if not (valid_username and valid_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid administrator credentials",
            headers={"WWW-Authenticate": "Basic"}
        )

    return credentials.username


def require_mutation_request(
    command_center_request: Annotated[
        str | None,
        Header(alias="X-Command-Center-Request")
    ] = None
):
    if command_center_request is None or not secrets.compare_digest(
        command_center_request,
        "1"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing or invalid request header"
        )
