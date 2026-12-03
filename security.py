"""Authentication, private media capabilities and request limits."""
import os
import re
from collections import defaultdict
from functools import lru_cache
from tempfile import SpooledTemporaryFile
from threading import Lock
from time import monotonic, time
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

bearer = HTTPBearer(auto_error=False)
GIB = 1024 ** 3
UPLOAD_LIMIT = int(os.getenv("OPTIVIA_VIDEO_MAX_BYTES", str(2 * GIB)))
AUDIO_LIMIT = int(os.getenv("OPTIVIA_AUDIO_MAX_BYTES", str(128 * 1024 ** 2)))
BODY_LIMIT = int(os.getenv("OPTIVIA_BODY_MAX_BYTES", str(max(UPLOAD_LIMIT, AUDIO_LIMIT) + 1024 ** 2)))
JSON_LIMIT = int(os.getenv("OPTIVIA_JSON_MAX_BYTES", str(4 * 1024 ** 2)))
RATE_LIMIT = int(os.getenv("OPTIVIA_RATE_PER_MINUTE", "600"))
WORK_RATE = int(os.getenv("OPTIVIA_WORK_PER_MINUTE", "15"))
MEDIA_TTL = int(os.getenv("OPTIVIA_MEDIA_TTL_SECONDS", "600"))
if min(UPLOAD_LIMIT, AUDIO_LIMIT, JSON_LIMIT, RATE_LIMIT, WORK_RATE) < 1:
    raise RuntimeError("Optivia limits must be positive")
if BODY_LIMIT <= max(UPLOAD_LIMIT, AUDIO_LIMIT) or not 1 <= MEDIA_TTL <= 900:
    raise RuntimeError("Check Optivia request-body and media ticket limits")

MEDIA_PATH = re.compile(
    r"/(?:download/[0-9a-f]{32}/final_clip_[1-5]\.mp4|"
    r"editor/[0-9a-f]{32}/[1-5]/(?:source|export/[0-9a-f]{32}))"
)


@lru_cache(maxsize=1)
def auth_config():
    url = os.getenv("SUPABASE_URL", "").rstrip("/")
    if not url.startswith("https://"):
        raise HTTPException(503, "Authentication is not configured")
    issuer = url + "/auth/v1"
    return issuer, jwt.PyJWKClient(issuer + "/.well-known/jwks.json", timeout=5)


def verify_access_token(token):
    issuer, jwks = auth_config()
    header = jwt.get_unverified_header(token)
    if header.get("alg") not in {"RS256", "ES256"} or not header.get("kid"):
        raise jwt.InvalidTokenError("Unsupported signing key")
    key = jwks.get_signing_key_from_jwt(token)
    claims = jwt.decode(token, key.key, algorithms=["RS256", "ES256"],
                        issuer=issuer, audience="authenticated",
                        options={"require": ["iss", "aud", "exp", "sub"]})
    if claims.get("role") != "authenticated" or claims.get("is_anonymous") is True:
        raise jwt.InvalidTokenError("Invalid user role")
    user = str(UUID(claims["sub"]))
    metadata = claims.get("app_metadata")
    plan = "pro" if isinstance(metadata, dict) and metadata.get("optivia_plan") == "pro" else "free"
    return user, plan


def unauthorized():
    return HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})


async def current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if not credentials:
        raise unauthorized()
    return await authenticate(request, credentials.credentials)


async def authenticate(request, token):
    if getattr(request.state, "user_id", None):
        return request.state.user_id
    try:
        user, plan = await run_in_threadpool(verify_access_token, token)
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, "Authentication is temporarily unavailable")
    except (jwt.PyJWTError, ValueError, TypeError):
        raise unauthorized()
    request.state.user_id = user
    request.state.plan = plan
    return user


def media_secret():
    secret = os.getenv("OPTIVIA_MEDIA_SIGNING_KEY", "")
    if len(secret.encode()) < 32:
        raise HTTPException(503, "Private media is not configured")
    return secret


def media_ticket(user, path):
    return jwt.encode({"sub": user, "path": path, "aud": "optivia-media",
                       "exp": int(time()) + MEDIA_TTL}, media_secret(), algorithm="HS256")


async def media_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials:
        return await authenticate(request, credentials.credentials)
    ticket = request.query_params.get("ticket")
    if not ticket or not MEDIA_PATH.fullmatch(request.url.path):
        raise unauthorized()
    try:
        claims = jwt.decode(ticket, media_secret(), algorithms=["HS256"], audience="optivia-media",
                            options={"require": ["exp", "sub", "path", "aud"]})
        if claims["path"] != request.url.path:
            raise jwt.InvalidTokenError("Wrong media path")
        return str(UUID(claims["sub"]))
    except (jwt.PyJWTError, ValueError, TypeError):
        raise unauthorized()


def private_path(root, *parts):
    candidate = root.joinpath(*parts)
    if candidate.resolve() != root.joinpath(*parts):
        raise HTTPException(404, "File not found")
    return candidate


class WindowLimits:
    def __init__(self):
        self.window = -1
        self.counts = defaultdict(int)
        self.lock = Lock()

    def allow(self, key, limit):
        minute = int(monotonic() // 60)
        with self.lock:
            if minute != self.window:
                self.window = minute
                self.counts.clear()
            if key not in self.counts and len(self.counts) >= 10000:
                return False
            if self.counts[key] >= limit:
                return False
            self.counts[key] += 1
            return True


work_limits = WindowLimits()


def limited_work(user):
    if not work_limits.allow(user, WORK_RATE):
        raise HTTPException(429, "Work limit reached", headers={"Retry-After": "60"})


class RequestLimits:
    """Bound bodies before multipart parsing, including requests without Content-Length."""
    def __init__(self, app):
        self.app = app
        self.rates = WindowLimits()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        ip = request.client.host if request.client else "unknown"
        if not self.rates.allow(ip, RATE_LIMIT):
            await JSONResponse({"detail": "Request limit reached"}, 429,
                               headers={"Retry-After": "60"})(scope, receive, send)
            return
        if request.method not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        path = request.url.path
        if path in {"/jobs", "/process-video", "/upload", "/transcribe-audio"}:
            try:
                await current_user(request, await bearer(request))
            except HTTPException as error:
                await JSONResponse({"detail": error.detail}, error.status_code,
                                   headers=error.headers)(scope, receive, send)
                return
        limit = (BODY_LIMIT if path in {"/jobs", "/process-video"} else
                 min(BODY_LIMIT, AUDIO_LIMIT + 1024 ** 2) if path in {"/upload", "/transcribe-audio"}
                 else JSON_LIMIT)
        too_large = JSONResponse({"detail": "Request body exceeds the allowed size"}, 413)
        length = request.headers.get("content-length")
        if length is not None and (not length.isdecimal() or len(length) > 20 or int(length) > limit):
            await too_large(scope, receive, send)
            return
        with SpooledTemporaryFile(max_size=512 * 1024) as body:
            size = 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                size += len(chunk)
                if size > limit:
                    await too_large(scope, receive, send)
                    return
                if chunk:
                    await run_in_threadpool(body.write, chunk)
                if not message.get("more_body"):
                    break
            await run_in_threadpool(body.seek, 0)
            remaining = size

            async def replay():
                nonlocal remaining
                if remaining < 0:
                    return await receive()
                data = await run_in_threadpool(body.read, min(65536, remaining))
                remaining -= len(data)
                more = remaining > 0
                if not more:
                    remaining = -1
                return {"type": "http.request", "body": data, "more_body": more}

            await self.app(scope, replay, send)
