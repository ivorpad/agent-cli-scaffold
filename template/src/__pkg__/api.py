"""HTTP layer for __PKG__.

Assume every captured value rotates: app ids, search keys, filter strings,
tokens. Mercadona's public Algolia app-id changed under a working client; orly
hardcoded a retrieval filter and carries a known-stale caveat to this day.

So: ship a last-known-good value, notice the stale signal, re-discover from the
live app, cache, and retry exactly once. Retrying more than once turns an
outage into a rate-limit ban.
"""

from __future__ import annotations

from typing import Any

import httpx

from agentis import AuthError, NotFoundError, TimeoutedError, UpstreamError, read_json, write_json

BASE = "https://example.invalid/api"

#: Captured from the live app. Treat as a hint, not a constant.
LAST_KNOWN: dict[str, str] = {"app_id": "REPLACE_ME"}

#: Status codes that mean "your captured parameters are stale", not "you asked
#: for something that isn't there". 404 is in here because a rotated endpoint
#: path looks exactly like a missing record.
STALE = {401, 403, 404}


def _cache_path(session) -> Any:
    return session.state / "discovered.json"


def discovered(session) -> dict[str, str]:
    return read_json(_cache_path(session), default=None) or dict(LAST_KNOWN)


def rediscover(session) -> dict[str, str]:
    """Re-read the live app for the parameters that rotate.

    Implement this against the real service: usually fetching the SPA bundle
    and regexing out the ids. Returning LAST_KNOWN unchanged is the honest
    placeholder, it makes the retry a no-op rather than pretending to work.
    """
    params = dict(LAST_KNOWN)
    write_json(_cache_path(session), params)
    return params


def request(
    session,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    **kwargs,
) -> Any:
    """One call, with the rotation retry and the error taxonomy applied."""
    params = discovered(session)
    for attempt in (1, 2):
        try:
            response = httpx.request(
                method,
                f"{BASE}{path}",
                headers={**_headers(params), **(headers or {})},
                timeout=30.0,
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            raise TimeoutedError(f"{method} {path} timed out") from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(f"{method} {path} failed: {exc}") from exc

        if response.status_code in STALE and attempt == 1:
            params = rediscover(session)
            continue
        if response.status_code in (401, 403):
            raise AuthError("credentials rejected")
        if response.status_code == 404:
            raise NotFoundError(f"no such resource: {path}")
        if response.status_code >= 500:
            raise UpstreamError(f"upstream returned {response.status_code}")
        response.raise_for_status()

        # Gateways re-issue the session on every response. Ignoring Set-Cookie
        # means slowly going stale; persisting it rolls the session forward.
        _persist_rotated(session, response)
        return response.json()
    raise UpstreamError("gave up after re-discovering credentials once")


def _headers(params: dict[str, str]) -> dict[str, str]:
    return {"accept": "application/json", "user-agent": "__PKG__"}


def _persist_rotated(session, response: httpx.Response) -> None:
    """Save re-issued cookies. Atomic, because agents run in parallel."""
    if not response.cookies:
        return
    # Walk the jar rather than dict(response.cookies): that raises CookieConflict
    # when one name exists for several domains.
    jar = {c.name: c.value for c in response.cookies.jar}
    write_json(session.state / "cookies.json", jar)
