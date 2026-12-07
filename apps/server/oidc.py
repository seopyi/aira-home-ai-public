"""구글·카카오 OIDC ID 토큰 검증.

앱은 공급자에게서 받은 ID 토큰(JWT)을 그대로 서버에 보낸다. 서버는 이것만 믿는다.
- 서명: 공급자가 공개한 JWKS(공개 키 목록)에서 토큰 머리의 `kid`에 맞는 RSA 키로 RS256 서명을 확인한다.
- `iss`: 그 공급자의 발급자 주소인지.
- `aud`: 우리 앱의 클라이언트 ID(구글) / 앱 키(카카오)인지. 다른 앱용으로 발급된 토큰을 막는다.
- `exp`·`iat`: 만료되지 않았는지 (시계 차이 60초 허용).
- `nonce`: 이번 로그인에 서버가 내준 값과 같은지. 훔친 토큰을 다른 로그인에 다시 쓰는 것을 막는다.
앱이 따로 보낸 이메일·이름은 보지 않는다. 신원은 검증된 토큰의 `sub`(공급자 안에서 바뀌지 않는 사용자 ID)이다.

공급자를 더 붙이려면(예: Apple) `PROVIDER_SPECS`에 한 줄을 더하고 환경 변수 이름을 정하면 된다.
"""
from __future__ import annotations

import hmac
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import jwt

logger = logging.getLogger("aria.auth.oidc")

ALLOWED_ALGORITHMS = ("RS256",)
CLOCK_SKEW_SECONDS = 60
JWKS_TTL_SECONDS = 6 * 60 * 60
JWKS_MIN_REFRESH_SECONDS = 60  # 모르는 kid가 와도 이보다 자주 다시 받지 않는다 (위조 토큰으로 공급자를 두드리지 못하게)
JWKS_FETCH_TIMEOUT = 5


class TokenError(ValueError):
    """ID 토큰을 믿을 수 없을 때. `reason`은 로그·테스트용 기계 코드."""

    def __init__(self, reason: str, message: str = "로그인 정보를 확인하지 못했어요. 다시 로그인해 주세요."):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    name: str
    issuers: tuple[str, ...]
    jwks_url: str
    audience_env: str
    # 이 공급자의 `email_verified=true`를 믿고 주인 이메일 확인에 써도 되는가.
    # 카카오 ID 토큰에는 email_verified가 없어 False다.
    trusts_verified_email: bool = False


PROVIDER_SPECS: dict[str, ProviderSpec] = {
    "google": ProviderSpec(
        id="google", name="구글",
        issuers=("https://accounts.google.com", "accounts.google.com"),
        jwks_url="https://www.googleapis.com/oauth2/v3/certs",
        audience_env="ARIA_GOOGLE_CLIENT_IDS",
        trusts_verified_email=True,
    ),
    "kakao": ProviderSpec(
        id="kakao", name="카카오",
        issuers=("https://kauth.kakao.com",),
        jwks_url="https://kauth.kakao.com/.well-known/jwks.json",
        audience_env="ARIA_KAKAO_APP_KEYS",
    ),
}


def configured_audiences(spec: ProviderSpec) -> tuple[str, ...]:
    """환경 변수의 클라이언트 ID / 앱 키 목록(쉼표 구분). 비어 있으면 그 공급자는 꺼진 것."""
    return tuple(value.strip() for value in os.getenv(spec.audience_env, "").split(",") if value.strip())


def available_providers() -> list[dict]:
    """앱이 버튼을 그릴 공급자 목록. 클라이언트 ID는 비밀값이 아니라 앱에도 들어가는 값이다."""
    result = []
    for spec in PROVIDER_SPECS.values():
        audiences = configured_audiences(spec)
        if audiences:
            result.append({"id": spec.id, "name": spec.name, "client_id": audiences[0]})
    return result


def _default_fetch(url: str) -> dict:
    import requests

    response = requests.get(url, timeout=JWKS_FETCH_TIMEOUT)
    response.raise_for_status()
    return response.json()


@dataclass
class JwksCache:
    """공급자 공개 키 캐시. 키는 몇 주~몇 달마다 바뀌므로 6시간 두고, 모르는 kid가 오면 한 번 다시 받는다."""

    url: str
    fetch: Callable[[str], dict] = _default_fetch
    clock: Callable[[], float] = time.monotonic
    _keys: dict[str, dict] = field(default_factory=dict)
    _fetched_at: float | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _refresh(self) -> None:
        try:
            document = self.fetch(self.url)
        except Exception as error:  # 네트워크 오류는 로그인 실패로 보낸다
            logger.warning("JWKS fetch failed url=%s error=%s", self.url, error)
            raise TokenError("jwks_unavailable", "로그인 서버 공개 키를 받지 못했어요. 잠시 뒤 다시 해 주세요.") from None
        keys = {key["kid"]: key for key in document.get("keys", []) if isinstance(key, dict) and key.get("kid")}
        self._keys = keys
        self._fetched_at = self.clock()

    def key_for(self, kid: str) -> dict:
        with self._lock:
            now = self.clock()
            stale = self._fetched_at is None or now - self._fetched_at >= JWKS_TTL_SECONDS
            if stale:
                self._refresh()
            elif kid not in self._keys and now - self._fetched_at >= JWKS_MIN_REFRESH_SECONDS:
                self._refresh()  # 공급자가 키를 막 바꿨을 수 있다
            key = self._keys.get(kid)
        if key is None:
            raise TokenError("unknown_kid")
        return key


_caches: dict[str, JwksCache] = {}
_caches_lock = threading.Lock()


def jwks_cache(spec: ProviderSpec) -> JwksCache:
    with _caches_lock:
        cache = _caches.get(spec.id)
        if cache is None or cache.url != spec.jwks_url:
            cache = _caches[spec.id] = JwksCache(spec.jwks_url)
        return cache


def set_jwks_cache(provider: str, cache: JwksCache | None) -> None:
    """테스트가 가짜 JWKS를 끼우는 곳. None이면 기본으로 되돌린다."""
    with _caches_lock:
        if cache is None:
            _caches.pop(provider, None)
        else:
            _caches[provider] = cache


@dataclass(frozen=True)
class VerifiedIdentity:
    provider: str
    subject: str
    email: str | None
    email_verified: bool


def verify_id_token(provider: str, id_token: str, expected_nonce: str) -> VerifiedIdentity:
    spec = PROVIDER_SPECS.get(provider)
    if spec is None:
        raise TokenError("unknown_provider")
    audiences = configured_audiences(spec)
    if not audiences:
        raise TokenError("provider_disabled")
    if not id_token or not expected_nonce:
        raise TokenError("missing_token")
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError:
        raise TokenError("malformed") from None
    if header.get("alg") not in ALLOWED_ALGORITHMS:
        # "alg": "none"이나 HS256(공개 키를 비밀 키처럼 쓰는 공격)을 서명 확인 전에 막는다.
        raise TokenError("bad_alg")
    kid = header.get("kid")
    if not kid:
        raise TokenError("missing_kid")
    try:
        key = jwt.PyJWK(jwks_cache(spec).key_for(str(kid)), algorithm="RS256").key
        claims = jwt.decode(
            id_token,
            key=key,
            algorithms=list(ALLOWED_ALGORITHMS),
            audience=list(audiences),
            issuer=list(spec.issuers),
            leeway=CLOCK_SKEW_SECONDS,
            options={"require": ["iss", "aud", "sub", "exp", "iat"]},
        )
    except TokenError:
        raise
    except jwt.ExpiredSignatureError:
        raise TokenError("expired") from None
    except jwt.InvalidAudienceError:
        raise TokenError("bad_audience") from None
    except jwt.InvalidIssuerError:
        raise TokenError("bad_issuer") from None
    except jwt.InvalidSignatureError:
        raise TokenError("bad_signature") from None
    except jwt.PyJWTError as error:
        raise TokenError(f"invalid:{type(error).__name__}") from None
    nonce = claims.get("nonce")
    if not isinstance(nonce, str) or not hmac.compare_digest(nonce, expected_nonce):
        raise TokenError("bad_nonce")
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip():
        raise TokenError("missing_sub")
    email = claims.get("email") if isinstance(claims.get("email"), str) else None
    email_verified = claims.get("email_verified") in (True, "true")
    return VerifiedIdentity(provider=spec.id, subject=subject, email=email, email_verified=email_verified)
