"""OAuth connect stubs.

Real provider OAuth is out of scope for this offline service. These stubs
return an authorization-shaped URL and an explicit exchange simulation without
any network call or credentials.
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
        "exchange_status": "simulated",
        "received_code": code,
        "note": "stub; no token was requested, issued, or stored",
    }
