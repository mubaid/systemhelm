"""JWT security contract (Gate 4b: python-jose -> PyJWT).

Crafting uses stdlib (hmac/base64) only, so these tests exercise whichever
JWT library backs ``backend.app.core.auth`` without depending on it.

Honest accounting: ``test_missing_sub_rejected`` is the one true migration
discriminator — python-jose silently ignores the PyJWT-style ``require``
option and ACCEPTS a token without ``sub`` (red before, green after).
Every other case below is a regression guard: rejected/accepted identically
by jose and PyJWT, locking zero session-behavior change.
"""

import base64
import hashlib
import hmac
import json
import time
from datetime import timedelta

from backend.app.core.auth import create_access_token, verify_token
from backend.app.schemas import settings


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _craft(payload: dict, header: dict | None = None, sign: bool = True) -> str:
    header = header or {"alg": "HS256", "typ": "JWT"}
    signing_input = f"{_b64u(json.dumps(header).encode())}.{_b64u(json.dumps(payload).encode())}"
    if not sign:
        return signing_input + "."
    sig = hmac.new(settings.jwt_secret_key.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64u(sig)}"


def _valid_payload(**overrides) -> dict:
    now = int(time.time())
    payload = {
        "sub": "root",
        "exp": now + 3600,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "type": "access",
    }
    payload.update(overrides)
    return payload


def test_alg_none_rejected():
    token = _craft(_valid_payload(), header={"alg": "none", "typ": "JWT"}, sign=False)
    assert verify_token(token) is None


def test_asymmetric_alg_confusion_rejected():
    # Header switched to an asymmetric name over an HMAC-signed payload.
    token = _craft(_valid_payload(), header={"alg": "RS256", "typ": "JWT"}, sign=True)
    assert verify_token(token) is None


def test_expired_rejected():
    token, _ = create_access_token("root", expires_delta=timedelta(seconds=-10))
    assert verify_token(token) is None


def test_wrong_issuer_rejected():
    assert verify_token(_craft(_valid_payload(iss="evil-issuer"))) is None


def test_wrong_audience_rejected():
    assert verify_token(_craft(_valid_payload(aud="evil-audience"))) is None


def test_missing_sub_rejected():
    """Migration discriminator: python-jose ACCEPTS this (ignores ``require``)."""
    payload = _valid_payload()
    del payload["sub"]
    assert verify_token(_craft(payload)) is None


def test_round_trip_preserves_claims_and_lifetime():
    token, expires_in = create_access_token("root")
    assert isinstance(token, str)
    payload = verify_token(token)
    assert payload is not None
    assert payload["sub"] == "root"
    assert payload["type"] == "access"
    assert expires_in == settings.jwt_expire_minutes * 60
    assert abs(payload["exp"] - (payload["iat"] + expires_in)) <= 5


def test_access_token_rejected_as_refresh():
    token, _ = create_access_token("root")
    assert verify_token(token, token_type="refresh") is None


def test_refresh_type_rejected_as_access():
    payload = _valid_payload(type="refresh")
    assert verify_token(_craft(payload), token_type="access") is None
    assert verify_token(_craft(payload), token_type="refresh") is not None


def test_missing_exp_rejected():
    payload = _valid_payload()
    del payload["exp"]
    assert verify_token(_craft(payload)) is None


def test_missing_iss_rejected():
    payload = _valid_payload()
    del payload["iss"]
    assert verify_token(_craft(payload)) is None


def test_missing_aud_rejected():
    payload = _valid_payload()
    del payload["aud"]
    assert verify_token(_craft(payload)) is None


def test_missing_iat_rejected():
    payload = _valid_payload()
    del payload["iat"]
    assert verify_token(_craft(payload)) is None
