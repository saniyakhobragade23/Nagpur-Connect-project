import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

from app import security
from app.config import Settings


@pytest.fixture
def signing_setup(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = "test-key"
    settings = Settings(supabase_url="https://nagpur-test.supabase.co")
    monkeypatch.setattr(security, "get_settings", lambda: settings)
    security._jwks_cache.clear()
    return private_key, public_jwk, settings


class JWKSResponse:
    def __init__(self, keys):
        self._data = {"keys": keys}

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


class JWKSClient:
    keys = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get(self, _url):
        return JWKSResponse(self.keys)


@pytest.mark.asyncio
async def test_supabase_token_signature_and_issuer_are_verified(monkeypatch, signing_setup):
    private_key, public_jwk, settings = signing_setup
    JWKSClient.keys = [public_jwk]
    monkeypatch.setattr(security.httpx, "AsyncClient", JWKSClient)
    claims = {
        "sub": "68db678d-3512-4c12-8f66-cd85bdb6fa02",
        "aud": "authenticated",
        "iss": settings.supabase_issuer,
        "iat": int(time.time()),
        "exp": int(time.time()) + 120,
        "role": "admin",
    }
    token = jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "test-key"})

    identity = await security.verify_access_token(token)

    assert str(identity.user_id) == claims["sub"]
    assert identity.email is None
    assert identity.claims["role"] == "admin"

    forged_issuer = jwt.encode(
        {**claims, "iss": "https://attacker.invalid"},
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    with pytest.raises(HTTPException) as error:
        await security.verify_access_token(forged_issuer)
    assert error.value.status_code == 401
