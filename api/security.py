import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Annotated

from fastapi import Cookie, Header, HTTPException, Response, status


SESSION_COOKIE_NAME = "nccc_session"
SESSION_LIFETIME_SECONDS = 30 * 24 * 60 * 60


def _configuration():
    username = os.getenv("NCCC_ADMIN_USERNAME")
    password = os.getenv("NCCC_ADMIN_PASSWORD")
    secret = os.getenv("NCCC_SESSION_SECRET")

    if not username or not password or not secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Administrator authentication is not configured"
        )

    return username, password, secret.encode()


def authenticate_admin(username, password):
    configured_username, configured_password, _ = _configuration()
    valid_username = secrets.compare_digest(username, configured_username)
    valid_password = secrets.compare_digest(password, configured_password)

    if not (valid_username and valid_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password"
        )

    return configured_username


def _encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_session_token(username, now=None):
    _, _, secret = _configuration()
    issued_at = int(time.time() if now is None else now)
    payload = json.dumps({
        "v": 1,
        "username": username,
        "issued_at": issued_at,
        "expires_at": issued_at + SESSION_LIFETIME_SECONDS
    }, separators=(",", ":")).encode()
    encoded_payload = _encode(payload)
    signature = hmac.new(
        secret,
        encoded_payload.encode(),
        hashlib.sha256
    ).digest()
    return f"{encoded_payload}.{_encode(signature)}"


def session_username(token, now=None):
    if not token or "." not in token:
        return None

    configured_username, _, secret = _configuration()
    encoded_payload, signature = token.split(".", 1)

    try:
        supplied_signature = _decode(signature)
        expected_signature = hmac.new(
            secret,
            encoded_payload.encode(),
            hashlib.sha256
        ).digest()

        if not hmac.compare_digest(supplied_signature, expected_signature):
            return None

        payload = json.loads(_decode(encoded_payload))
        current_time = int(time.time() if now is None else now)
    except (ValueError, TypeError, UnicodeDecodeError, json.JSONDecodeError):
        return None

    if (
        payload.get("v") != 1
        or not secrets.compare_digest(
            str(payload.get("username", "")),
            configured_username
        )
        or payload.get("expires_at", 0) <= current_time
        or payload.get("issued_at", current_time + 1) > current_time
        or payload.get("expires_at", 0) > (
            payload.get("issued_at", 0) + SESSION_LIFETIME_SECONDS
        )
    ):
        return None

    return configured_username


def set_session_cookie(response: Response, username, secure=True):
    response.set_cookie(
        SESSION_COOKIE_NAME,
        create_session_token(username),
        max_age=SESSION_LIFETIME_SECONDS,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/"
    )


def clear_session_cookie(response: Response, secure=True):
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/"
    )


def require_admin(
    session_token: Annotated[
        str | None,
        Cookie(alias=SESSION_COOKIE_NAME)
    ] = None
):
    _configuration()
    username = session_username(session_token)

    if username is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in required"
        )

    return username



def require_homarr_read(
    session_token: Annotated[
        str | None, Cookie(alias=SESSION_COOKIE_NAME)
    ] = None,
    authorization: Annotated[
        str | None, Header(alias="Authorization")
    ] = None
):
    token = os.getenv("NCCC_HOMARR_TOKEN")
    if token and authorization:
        scheme, _, supplied = authorization.partition(" ")
        if scheme.lower() == "bearer" and secrets.compare_digest(
            supplied.encode(), token.encode()
        ):
            return "homarr"
    return require_admin(session_token)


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
