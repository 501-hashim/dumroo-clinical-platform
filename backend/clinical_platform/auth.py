"""Researcher sign-in with password credentials and optional Google OAuth."""
import base64
import hashlib
import os
import secrets
import time
from threading import Lock
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/auth")
sessions = {}
attempts = {}
lock = Lock()
COOKIE = "hexa_session"


def authenticated(request):
    token = request.cookies.get(COOKIE, "")
    with lock:
        return sessions.get(token, 0) > time.time()


def signed_in(request, response):
    token = secrets.token_urlsafe(32)
    now = time.time()
    with lock:
        for old in list(sessions):
            if sessions[old] <= now:
                del sessions[old]
        sessions[token] = now + 8 * 3600
    response.set_cookie(COOKIE, token, max_age=8 * 3600, httponly=True,
                        secure=request.url.scheme == "https", samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    return response


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


@router.post("/login")
def login(data: Credentials, request: Request):
    host = request.client.host if request.client else "unknown"
    now = time.time()
    with lock:
        for client in list(attempts):
            if attempts[client][1] < now - 300:
                del attempts[client]
        count, started = attempts.get(host, (0, now))
        if count >= 10:
            raise HTTPException(429, "Too many attempts. Try again in five minutes.")
        attempts[host] = (count + 1, started)
    expected = os.getenv("RESEARCH_PASSWORD_HASH", "")
    username = os.getenv("RESEARCH_USERNAME", "")
    if not expected or not username:
        raise HTTPException(503, "Researcher accounts require administrator setup.")
    try:
        salt, digest = expected.split(":")
        actual = hashlib.scrypt(data.password.encode(), salt=bytes.fromhex(salt),
                                n=16384, r=8, p=1).hex()
    except ValueError:
        raise HTTPException(503, "Researcher accounts require administrator setup.")
    valid_password = secrets.compare_digest(actual, digest)
    valid_user = secrets.compare_digest(data.username.strip().encode(), username.encode())
    if not (valid_password and valid_user):
        raise HTTPException(401, "Incorrect username or password.")
    with lock:
        attempts.pop(host, None)
    return signed_in(request, JSONResponse({"authenticated": True}))


@router.post("/logout")
def logout(request: Request):
    with lock:
        sessions.pop(request.cookies.get(COOKIE, ""), None)
    response = JSONResponse({"authenticated": False})
    response.delete_cookie(COOKIE)
    return response


@router.get("/google")
def google(request: Request):
    required = ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_ALLOWED_EMAILS", "GOOGLE_REDIRECT_URI"]
    if not all(os.getenv(name) for name in required):
        raise HTTPException(503, "Google sign-in requires administrator setup. Please use your username and password.")
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    params = dict(client_id=os.environ["GOOGLE_CLIENT_ID"],
                  redirect_uri=os.environ["GOOGLE_REDIRECT_URI"],
                  response_type="code", scope="openid email",
                  state=state, code_challenge=challenge, code_challenge_method="S256")
    response = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params), status_code=303)
    for name, value in [("hexa_oauth_state", state), ("hexa_oauth_verifier", verifier)]:
        response.set_cookie(name, value, max_age=600, httponly=True,
                            secure=request.url.scheme == "https", samesite="lax", path="/auth")
    return response


@router.get("/google/callback")
async def google_callback(request: Request):
    state = request.query_params.get("state", "")
    expected = request.cookies.get("hexa_oauth_state", "")
    verifier = request.cookies.get("hexa_oauth_verifier", "")
    response = RedirectResponse("/#sign-in", status_code=303)
    try:
        if not expected or not verifier or not secrets.compare_digest(state, expected):
            raise ValueError("Invalid OAuth state")
        async with httpx.AsyncClient(timeout=15) as client:
            token = await client.post("https://oauth2.googleapis.com/token", data={
                "code": request.query_params.get("code", ""),
                "client_id": os.environ["GOOGLE_CLIENT_ID"],
                "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
                "redirect_uri": os.environ["GOOGLE_REDIRECT_URI"],
                "grant_type": "authorization_code", "code_verifier": verifier})
            token.raise_for_status()
            user = await client.get("https://openidconnect.googleapis.com/v1/userinfo",
                                    headers={"Authorization": "Bearer " + token.json()["access_token"]})
            user.raise_for_status()
        profile = user.json()
        allowed = {email.strip().lower() for email in os.environ["GOOGLE_ALLOWED_EMAILS"].split(",")}
        if profile.get("email_verified") is not True or profile.get("email", "").lower() not in allowed:
            raise ValueError("Research access is not authorized")
        response = signed_in(request, RedirectResponse("/#auth-success", status_code=303))
    except (ValueError, KeyError, httpx.HTTPError):
        response = RedirectResponse("/#google-error", status_code=303)
    for name in ["hexa_oauth_state", "hexa_oauth_verifier"]:
        response.delete_cookie(name, path="/auth")
    return response

@router.get("/providers")
def providers():
    return {"google": all(os.getenv(name) for name in [
        "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_ALLOWED_EMAILS", "GOOGLE_REDIRECT_URI"])}
