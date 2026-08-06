"""Session validation for backend routes.

The frontend (Next.js, Regular Web App) owns the Auth0 session as an
encrypted, HttpOnly cookie set by @auth0/nextjs-auth0. The backend has no
way to decrypt that cookie itself, so it forwards the browser's Cookie
header to the frontend's own /auth/profile route (mounted by the SDK) and
trusts that answer instead of reimplementing the SDK's session format.
"""

import os

import httpx

FRONTEND_INTERNAL_URL = os.environ.get("FRONTEND_INTERNAL_URL", "http://localhost:3000")


class Unauthenticated(Exception):
    pass


async def verify_session(cookie_header: str | None) -> dict:
    if not cookie_header:
        raise Unauthenticated("no session cookie")

    async with httpx.AsyncClient(timeout=5) as client:
        try:
            resp = await client.get(
                f"{FRONTEND_INTERNAL_URL}/auth/profile",
                headers={"Cookie": cookie_header},
            )
        except httpx.HTTPError as exc:
            raise Unauthenticated("session check failed") from exc

    if resp.status_code != 200:
        raise Unauthenticated("invalid session")

    try:
        return resp.json()
    except ValueError as exc:
        raise Unauthenticated("session check returned non-JSON") from exc
