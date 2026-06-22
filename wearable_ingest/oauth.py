"""OAuth connect stubs.

Real provider OAuth is out of scope for this offline service. These stubs
return the shape of an authorization handoff and a token exchange without any
network call or real credentials, so the connect flow can be exercised end to
end against fixtures.
"""

from __future__ import annotations


def authorize_url(provider: str, state: str = "demo-state") -> dict:
    return {
        "provider": provider,
        "authorize_url": (
            f"https://example.invalid/oauth/{provider}/authorize"
            f"?client_id=stub-client&response_type=code&state={state}"
        ),
        "note": "stub; no real OAuth, no network",
    }


def exchange_code(provider: str, code: str) -> dict:
    return {
        "provider": provider,
        "access_token": "stub-access-token",
        "refresh_token": "stub-refresh-token",
        "token_type": "bearer",
        "expires_in": 3600,
        "received_code": code,
        "note": "stub; no real OAuth, no network",
    }
