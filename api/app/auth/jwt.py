"""Verifikasi access token Supabase. Hanya origin proyek dari konfigurasi."""
import json
import re
from threading import Lock
from time import monotonic
from uuid import UUID

import jwt
import requests


class AuthUnavailable(Exception):
    """Kunci tidak dapat diperoleh. Jangan menerima token tanpa verifikasi."""


def _fetch_keys(url: str) -> dict:
    with requests.Session() as session:
        session.trust_env = False  # Jangan kirim kredensial .netrc.
        with session.get(url, timeout=(2, 3), allow_redirects=False, stream=True) as response:
            if response.status_code != 200:
                raise AuthUnavailable
            data = bytearray()
            for chunk in response.iter_content(8192):
                data.extend(chunk)
                if len(data) > 65536:
                    raise AuthUnavailable
    return json.loads(data)


def _parse_keys(document: dict) -> dict[str, jwt.PyJWK]:
    if not isinstance(document, dict) or not isinstance(document.get("keys"), list):
        raise AuthUnavailable
    result = {}
    for obj in document["keys"]:
        if not isinstance(obj, dict):
            raise AuthUnavailable
        if (obj.get("kty"), obj.get("crv"), obj.get("alg"), obj.get("use")) != (
            "EC", "P-256", "ES256", "sig"
        ):
            continue
        kid = obj.get("kid")
        if (not isinstance(kid, str) or not kid or kid in result or "d" in obj
                or not all(isinstance(obj.get(k), str) for k in ("x", "y"))):
            raise AuthUnavailable
        result[kid] = jwt.PyJWK.from_dict(obj, algorithm="ES256")
    if not result:
        raise AuthUnavailable
    return result


class TokenVerifier:
    def __init__(self, origin: str):
        if not re.fullmatch(r"https://[a-z0-9]+\.supabase\.co", origin):
            raise ValueError("SUPABASE_URL harus berupa origin HTTPS proyek Supabase")
        self.issuer = origin + "/auth/v1"
        self._keys = {}
        self._expires = self._retry_after = 0.0
        self._lock = Lock()

    def _key(self, kid: str) -> jwt.PyJWK:
        # Satu refresh per proses, termasuk saat banyak kid palsu datang bersamaan.
        with self._lock:
            now = monotonic()
            if now >= self._expires or kid not in self._keys:
                if now >= self._retry_after:
                    self._retry_after = now + 10
                    try:
                        self._keys = _parse_keys(_fetch_keys(self.issuer + "/.well-known/jwks.json"))
                    except (requests.RequestException, jwt.PyJWTError, ValueError, TypeError,
                            KeyError, OverflowError, RecursionError) as exc:
                        raise AuthUnavailable from exc
                    self._expires = monotonic() + 300
                elif now >= self._expires:
                    raise AuthUnavailable
            if kid not in self._keys:
                raise jwt.InvalidTokenError()
            return self._keys[kid]

    def verify(self, token: str) -> UUID:
        if len(token) > 8192 or not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token, re.ASCII):
            raise jwt.InvalidTokenError()
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if (header.get("alg") != "ES256" or not isinstance(kid, str)
                    or not 0 < len(kid) <= 128
                    or {"crit", "jku", "jwk", "x5u", "b64"}.intersection(header)):
                raise jwt.InvalidTokenError()
            claims = jwt.decode(
                token, self._key(kid).key, algorithms=["ES256"], issuer=self.issuer,
                audience="authenticated",
                options={"require": ["iss", "aud", "sub", "iat", "exp", "role", "is_anonymous"],
                        "strict_aud": True},
            )
            if (claims["role"] != "authenticated" or claims["is_anonymous"] is not False
                    or not isinstance(claims["sub"], str)
                    or any(type(claims[k]) is not int for k in ("exp", "iat", "nbf") if k in claims)
                    or claims["exp"] <= claims["iat"]):
                raise jwt.InvalidTokenError()
            uid = UUID(claims["sub"])
            if not uid.int or str(uid) != claims["sub"]:
                raise jwt.InvalidTokenError()
            return uid
        except (ValueError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
            raise jwt.InvalidTokenError() from exc
