import asyncio
import hashlib
import secrets

import httpx

from clinical_platform.api import app
from clinical_platform.auth import attempts, sessions


def test_password_login_and_logout(monkeypatch):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(b"test-password", salt=salt, n=16384, r=8, p=1).hex()
    monkeypatch.setenv("RESEARCH_USERNAME", "researcher")
    monkeypatch.setenv("RESEARCH_PASSWORD_HASH", salt.hex() + ":" + digest)
    attempts.clear()
    sessions.clear()

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            bad = await client.post("/auth/login", json={"username": "researcher", "password": "wrong"})
            assert bad.status_code == 401
            response = await client.post("/auth/login", json={"username": "researcher", "password": "test-password"})
            assert response.status_code == 200
            assert "HttpOnly" in response.headers["set-cookie"]
            assert (await client.post("/auth/logout")).status_code == 200
            assert not client.cookies.get("hexa_session")
            assert (await client.get("/datasets")).status_code == 403
    asyncio.run(check())


def test_google_configuration_and_state(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/auth/providers")).json() == {"google": False}
            assert (await client.get("/auth/google")).status_code == 503
            response = await client.get("/auth/google/callback?state=invalid", follow_redirects=False)
            assert response.headers["location"] == "/#google-error"
    asyncio.run(check())
