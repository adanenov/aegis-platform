"""Single administrator login. Viewing is public, every change needs a session.

The session is a signed cookie, so any replica can check it without shared storage.
"""

import asyncio
import hashlib
import hmac
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from src.config import settings

COOKIE = "aegis_session"
SESSION_SECONDS = 12 * 3600
FAILED_LOGIN_DELAY = 1.0

router = APIRouter(prefix="/api/auth")


class LoginRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=200)


def _configured() -> bool:
    return bool(settings.ADMIN_PASSWORD and settings.SESSION_KEY)


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def _sign(expires: str) -> str:
    # The password is part of the key, so changing it ends all sessions
    key = hashlib.sha256(f"{settings.SESSION_KEY}:{settings.ADMIN_PASSWORD}".encode()).digest()
    return hmac.new(key, expires.encode(), hashlib.sha256).hexdigest()


def _is_admin(request: Request) -> bool:
    if not _configured():
        return False
    expires, _, signature = request.cookies.get(COOKIE, "").partition(".")
    if not _same(signature, _sign(expires)):
        return False
    return expires.isdigit() and int(expires) > time.time()


def _check_origin(request: Request) -> None:
    """Block requests that another site makes with the administrator's cookie."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cross-site request rejected")


def require_admin(request: Request) -> None:
    if not _is_admin(request):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Administrator login required")
    _check_origin(request)


def require_webhook(request: Request) -> None:
    """Alertmanager sends a bearer token; the administrator may also send a test alert."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if (
        settings.WEBHOOK_TOKEN
        and scheme.lower() == "bearer"
        and _same(token.strip(), settings.WEBHOOK_TOKEN)
    ):
        return
    require_admin(request)


@router.get("/me")
def me(request: Request):
    return {"admin": _is_admin(request), "login_available": _configured()}


@router.post("/login")
async def login(payload: LoginRequest, request: Request, response: Response):
    _check_origin(request)
    if not _configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Login is not configured")
    if not _same(payload.password, settings.ADMIN_PASSWORD):
        await asyncio.sleep(FAILED_LOGIN_DELAY)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong password")
    expires = str(int(time.time()) + SESSION_SECONDS)
    response.set_cookie(
        COOKIE,
        f"{expires}.{_sign(expires)}",
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
    )
    return {"admin": True}


@router.post("/logout")
def logout(request: Request, response: Response):
    _check_origin(request)
    response.delete_cookie(COOKIE, httponly=True, samesite="strict")
    return {"admin": False}
