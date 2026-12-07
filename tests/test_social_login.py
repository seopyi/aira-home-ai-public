"""구글·카카오 로그인 → 기기 토큰 발급 계약 테스트.

로컬에서 만든 RSA 키로 가짜 JWKS와 ID 토큰을 만든다. 외부 네트워크를 부르지 않는다.
"""
from __future__ import annotations

import os
import sqlite3
import time
import unittest
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database
ensure_test_import_paths()

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from apps.server import oidc
from apps.server.auth_scopes import PUBLIC, SELF, USER_SCOPES, required_scope
from apps.server.main import app
from apps.server.rate_limit import LOGIN_LIMITER, NONCE_LIMITER, RateLimiter
from aria_core.db import auth_identities as identities
from aria_core.db import device_auth as store

GOOGLE_CLIENT = "1234-ios.apps.googleusercontent.com"
KAKAO_KEY = "kakao-native-app-key"
ISSUERS = {"google": "https://accounts.google.com", "kakao": "https://kauth.kakao.com"}
AUDIENCES = {"google": GOOGLE_CLIENT, "kakao": KAKAO_KEY}


def new_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwk_of(private_key, kid: str) -> dict:
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    return {**jwk, "kid": kid, "alg": "RS256", "use": "sig"}


class FakeProvider:
    """공급자 하나 흉내: 서명 키와 JWKS 문서, 받아 간 횟수."""

    def __init__(self, provider: str):
        self.provider = provider
        self.key = new_key()
        self.kid = f"{provider}-key-1"
        self.fetches = 0
        self.now = 1000.0
        self.cache = oidc.JwksCache(oidc.PROVIDER_SPECS[provider].jwks_url, fetch=self.fetch, clock=lambda: self.now)

    def fetch(self, url: str) -> dict:
        self.fetches += 1
        return {"keys": [jwk_of(self.key, self.kid)]}

    def token(self, *, sub="sub-1", nonce="", aud=None, iss=None, exp_in=3600, key=None, kid=None,
              headers=None, **extra) -> str:
        now = int(time.time())
        claims = {"iss": iss or ISSUERS[self.provider], "aud": aud or AUDIENCES[self.provider], "sub": sub,
                  "iat": now, "exp": now + exp_in, "nonce": nonce, **extra}
        return jwt.encode(claims, key or self.key, algorithm="RS256",
                          headers={"kid": kid or self.kid, **(headers or {})})


class SocialLoginTestCase(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database()
        self.db_path = db.__enter__()
        self.addCleanup(db.__exit__, None, None, None)
        env = patch.dict(os.environ, {
            "ARIA_AUTH_MODE": "log",
            "ARIA_GOOGLE_CLIENT_IDS": GOOGLE_CLIENT,
            "ARIA_KAKAO_APP_KEYS": KAKAO_KEY,
            "ARIA_OWNER_EMAILS": "",
            "ARIA_OWNER_IDENTITIES": "",
            "ARIA_OWNER_USER_ID": "",
        })
        env.start()
        self.addCleanup(env.stop)
        self.google = FakeProvider("google")
        self.kakao = FakeProvider("kakao")
        oidc.set_jwks_cache("google", self.google.cache)
        oidc.set_jwks_cache("kakao", self.kakao.cache)
        self.addCleanup(oidc.set_jwks_cache, "google", None)
        self.addCleanup(oidc.set_jwks_cache, "kakao", None)
        LOGIN_LIMITER.reset()
        NONCE_LIMITER.reset()
        self.addCleanup(LOGIN_LIMITER.reset)
        self.addCleanup(NONCE_LIMITER.reset)
        self.client = TestClient(app)

    def nonce(self) -> str:
        response = self.client.post("/api/auth/nonce")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["nonce"]

    def login(self, fake: FakeProvider, *, sub="sub-1", invite_code=None, token_nonce=None, headers=None,
              **claims):
        nonce = self.nonce()
        body = {"provider": fake.provider, "nonce": nonce, "device_name": "아이폰",
                "id_token": fake.token(sub=sub, nonce=nonce if token_nonce is None else token_nonce, **claims)}
        if invite_code:
            body["invite_code"] = invite_code
        return self.client.post("/api/auth/login", json=body, headers=headers or {})

    def rows(self, sql: str) -> list[tuple]:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(sql).fetchall()


class TokenVerificationTests(SocialLoginTestCase):
    def test_valid_token_returns_sub_only_identity(self):
        token = self.google.token(sub="g-42", nonce="n-1", email="me@example.com", email_verified=True)
        verified = oidc.verify_id_token("google", token, "n-1")
        self.assertEqual((verified.provider, verified.subject, verified.email_verified), ("google", "g-42", True))

    def assert_refused(self, reason: str, provider: str, token: str, nonce: str = "n-1"):
        with self.assertRaises(oidc.TokenError) as caught:
            oidc.verify_id_token(provider, token, nonce)
        self.assertEqual(caught.exception.reason, reason)

    def test_forged_signature_is_refused(self):
        forged = self.google.token(nonce="n-1", key=new_key())  # 같은 kid, 다른 키로 서명
        self.assert_refused("bad_signature", "google", forged)

    def test_other_audience_is_refused(self):
        self.assert_refused("bad_audience", "google", self.google.token(nonce="n-1", aud="someone-elses-app"))
        # 카카오 토큰을 구글 앱 키로 위장해도 발급자가 다르다
        self.assert_refused("bad_audience", "kakao", self.kakao.token(nonce="n-1", aud=GOOGLE_CLIENT))

    def test_other_issuer_is_refused(self):
        self.assert_refused("bad_issuer", "google", self.google.token(nonce="n-1", iss="https://evil.example"))

    def test_expired_token_is_refused_after_clock_skew(self):
        self.assert_refused("expired", "google", self.google.token(nonce="n-1", exp_in=-120))
        oidc.verify_id_token("google", self.google.token(nonce="n-1", exp_in=-30), "n-1")  # 60초 안은 허용

    def test_nonce_mismatch_or_missing_is_refused(self):
        self.assert_refused("bad_nonce", "google", self.google.token(nonce="other"))
        token = jwt.encode({"iss": ISSUERS["google"], "aud": GOOGLE_CLIENT, "sub": "x",
                            "iat": int(time.time()), "exp": int(time.time()) + 600},
                           self.google.key, algorithm="RS256", headers={"kid": self.google.kid})
        self.assert_refused("bad_nonce", "google", token)

    def test_none_and_hmac_algorithms_are_refused_before_signature_check(self):
        unsigned = jwt.encode({"sub": "x", "nonce": "n-1"}, None, algorithm="none", headers={"kid": self.google.kid})
        self.assert_refused("bad_alg", "google", unsigned)
        hmac_token = jwt.encode({"sub": "x", "nonce": "n-1"}, "public-key-as-secret-0123456789abcdef",
                                algorithm="HS256", headers={"kid": self.google.kid})
        self.assert_refused("bad_alg", "google", hmac_token)

    def test_disabled_provider_is_refused(self):
        with patch.dict(os.environ, {"ARIA_KAKAO_APP_KEYS": ""}):
            self.assert_refused("provider_disabled", "kakao", self.kakao.token(nonce="n-1"))

    def test_jwks_is_cached_and_refetched_only_for_new_kid_after_min_interval(self):
        for _ in range(3):
            oidc.verify_id_token("google", self.google.token(nonce="n-1"), "n-1")
        self.assertEqual(self.google.fetches, 1)
        rotated = new_key()
        token = self.google.token(nonce="n-1", key=rotated, kid="google-key-2")
        self.assert_refused("unknown_kid", "google", token)  # 방금 받았으니 다시 받지 않는다
        self.assertEqual(self.google.fetches, 1)
        self.google.key, self.google.kid = rotated, "google-key-2"  # 공급자가 키를 바꿈
        self.google.now += oidc.JWKS_MIN_REFRESH_SECONDS
        oidc.verify_id_token("google", token, "n-1")
        self.assertEqual(self.google.fetches, 2)
        self.google.now += oidc.JWKS_TTL_SECONDS  # 오래되면 새로 받는다
        oidc.verify_id_token("google", self.google.token(nonce="n-1"), "n-1")
        self.assertEqual(self.google.fetches, 3)

    def test_jwks_fetch_failure_is_a_login_failure_not_a_crash(self):
        def broken(url):
            raise OSError("offline")
        oidc.set_jwks_cache("google", oidc.JwksCache(oidc.PROVIDER_SPECS["google"].jwks_url, fetch=broken))
        self.assert_refused("jwks_unavailable", "google", self.google.token(nonce="n-1"))


class LoginFlowTests(SocialLoginTestCase):
    def test_providers_lists_only_configured_ones(self):
        self.assertEqual([p["id"] for p in self.client.get("/api/auth/providers").json()["providers"]],
                         ["google", "kakao"])
        with patch.dict(os.environ, {"ARIA_GOOGLE_CLIENT_IDS": "", "ARIA_KAKAO_APP_KEYS": " "}):
            self.assertEqual(self.client.get("/api/auth/providers").json()["providers"], [])
        with patch.dict(os.environ, {"ARIA_KAKAO_APP_KEYS": ""}):
            body = self.client.get("/api/auth/providers").json()
            self.assertEqual(body["providers"], [{"id": "google", "name": "구글", "client_id": GOOGLE_CLIENT}])
            refused = self.login(self.kakao)
            self.assertEqual((refused.status_code, refused.json()["error"]), (404, "provider_unavailable"))

    def test_first_login_without_invite_is_refused_and_creates_nothing(self):
        response = self.login(self.google, sub="stranger")
        self.assertEqual((response.status_code, response.json()["error"]), (403, "signup_requires_invite"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM auth_identities"), [(0,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM auth_devices"), [(0,)])

    def test_signup_with_invite_links_identity_and_next_login_needs_no_invite(self):
        invite = store.create_invite("friend", ["events:read", "tasks:read"])
        first = self.login(self.kakao, sub="k-7", invite_code=invite["code"])
        self.assertEqual(first.status_code, 200, first.text)
        body = first.json()
        self.assertEqual((body["user_id"], body["role"], body["created"]), ("friend", "user", True))
        self.assertEqual(body["scopes"], ["events:read", "tasks:read"])
        self.assertEqual(body["identity"]["linked_via"], "invite")
        device, _ = store.authenticate(body["token"])
        self.assertEqual(device.user_id, "friend")
        # 토큰 원문은 저장하지 않는다
        self.assertNotIn(body["token"], str(self.rows("SELECT * FROM auth_devices")))

        again = self.login(self.kakao, sub="k-7")
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual((again.json()["user_id"], again.json()["created"]), ("friend", False))
        # 초대 코드는 한 번만 쓰인다: 다른 계정이 같은 코드로 가입할 수 없다
        reused = self.login(self.google, sub="g-other", invite_code=invite["code"])
        self.assertEqual((reused.status_code, reused.json()["error"]), (400, "invite_invalid"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM auth_identities"), [(1,)])

    def test_owner_email_links_default_user_as_admin_only_with_verified_google_email(self):
        with patch.dict(os.environ, {"ARIA_OWNER_EMAILS": "Owner@Example.com"}):
            unverified = self.login(self.google, sub="g-owner", email="owner@example.com", email_verified=False)
            self.assertEqual(unverified.status_code, 403)
            # 카카오 ID 토큰에는 email_verified가 없어 이메일로 주인을 정하지 않는다
            kakao = self.login(self.kakao, sub="k-owner", email="owner@example.com", email_verified=True)
            self.assertEqual(kakao.status_code, 403)
            owner = self.login(self.google, sub="g-owner", email="owner@example.com", email_verified=True)
        self.assertEqual(owner.status_code, 200, owner.text)
        body = owner.json()
        self.assertEqual((body["user_id"], body["role"], body["identity"]["linked_via"]), ("default", "admin", "owner"))
        self.assertEqual(set(body["scopes"]), set(USER_SCOPES))
        # 설정을 지운 뒤에도 연결은 sub로 남는다 (이메일은 처음 연결할 때만 본다)
        later = self.login(self.google, sub="g-owner")
        self.assertEqual((later.json()["user_id"], later.json()["role"]), ("default", "admin"))

    def test_owner_identity_setting_works_for_kakao(self):
        with patch.dict(os.environ, {"ARIA_OWNER_IDENTITIES": "kakao:k-owner", "ARIA_OWNER_USER_ID": "me"}):
            response = self.login(self.kakao, sub="k-owner")
        self.assertEqual((response.json()["user_id"], response.json()["role"]), ("me", "admin"))

    def test_owner_links_second_provider_and_both_log_into_same_user(self):
        with patch.dict(os.environ, {"ARIA_OWNER_EMAILS": "owner@example.com"}):
            google = self.login(self.google, sub="g-owner", email="owner@example.com", email_verified=True).json()
        nonce = self.nonce()
        link = self.client.post("/api/auth/identities", headers={"Authorization": f"Bearer {google['token']}"},
                                json={"provider": "kakao", "nonce": nonce, "id_token": self.kakao.token(sub="k-owner", nonce=nonce)})
        self.assertEqual(link.status_code, 201, link.text)
        self.assertEqual(link.json()["identity"]["linked_via"], "link")
        kakao = self.login(self.kakao, sub="k-owner").json()
        self.assertEqual((kakao["user_id"], kakao["role"]), ("default", "admin"))
        mine = self.client.get("/api/auth/identities", headers={"Authorization": f"Bearer {kakao['token']}"}).json()
        self.assertEqual(sorted(row["provider"] for row in mine["identities"]), ["google", "kakao"])

    def test_identity_of_another_user_cannot_be_linked(self):
        friend = self.login(self.kakao, sub="k-friend",
                            invite_code=store.create_invite("friend", ["tasks:read"])["code"]).json()
        other = self.login(self.google, sub="g-alice",
                           invite_code=store.create_invite("alice", ["tasks:read"])["code"]).json()
        nonce = self.nonce()
        response = self.client.post("/api/auth/identities", headers={"Authorization": f"Bearer {other['token']}"},
                                    json={"provider": "kakao", "nonce": nonce,
                                          "id_token": self.kakao.token(sub="k-friend", nonce=nonce)})
        self.assertEqual((response.status_code, response.json()["error"]), (409, "identity_already_linked"))
        self.assertEqual(friend["user_id"], "friend")

    def test_link_requires_device_token(self):
        nonce = self.nonce()
        response = self.client.post("/api/auth/identities", json={
            "provider": "kakao", "nonce": nonce, "id_token": self.kakao.token(nonce=nonce)})
        self.assertEqual(response.status_code, 401)

    def test_nonce_is_single_use_and_server_issued(self):
        invite = store.create_invite("friend", ["tasks:read"])
        nonce = self.nonce()
        token = self.kakao.token(sub="k-1", nonce=nonce)
        body = {"provider": "kakao", "nonce": nonce, "id_token": token, "device_name": "아이폰",
                "invite_code": invite["code"]}
        self.assertEqual(self.client.post("/api/auth/login", json=body).status_code, 200)
        replay = self.client.post("/api/auth/login", json=body)  # 훔친 토큰 + nonce를 다시 보내도
        self.assertEqual((replay.status_code, replay.json()["error"]), (400, "nonce_invalid"))
        made_up = self.client.post("/api/auth/login", json={**body, "nonce": "client-made",
                                                            "id_token": self.kakao.token(nonce="client-made")})
        self.assertEqual(made_up.json()["error"], "nonce_invalid")

    def test_bad_token_through_api_is_401_and_burns_nonce(self):
        response = self.login(self.google, token_nonce="wrong")
        self.assertEqual((response.status_code, response.json()["error"]), (401, "id_token_invalid"))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM auth_login_nonces"), [(0,)])

    def test_disabled_identity_cannot_log_in(self):
        invite = store.create_invite("friend", ["tasks:read"])
        self.login(self.kakao, sub="k-1", invite_code=invite["code"])
        identity = identities.find_identity("kakao", "k-1")
        self.assertTrue(identities.disable_identity(identity["id"]))
        response = self.login(self.kakao, sub="k-1")
        self.assertEqual((response.status_code, response.json()["error"]), (403, "identity_disabled"))


class RateLimitAndScopeTests(SocialLoginTestCase):
    def test_login_is_rate_limited_per_ip(self):
        for _ in range(LOGIN_LIMITER.limit):
            self.assertNotEqual(self.login(self.google, sub="x").status_code, 429)
        limited = self.login(self.google, sub="x")
        self.assertEqual((limited.status_code, limited.json()["error"]), (429, "rate_limited"))
        self.assertGreater(int(limited.headers["Retry-After"]), 0)
        # 다른 IP(Cloudflare가 넣는 실제 IP)는 따로 센다
        other = self.login(self.google, sub="x", headers={"CF-Connecting-IP": "203.0.113.9"})
        self.assertEqual(other.status_code, 403)

    def test_invite_register_is_rate_limited(self):
        for _ in range(LOGIN_LIMITER.limit):
            self.client.post("/api/auth/register", json={"invite_code": "AAAA-AAAA-AAAA-AAAA", "device_name": "x"})
        limited = self.client.post("/api/auth/register", json={"invite_code": "AAAA", "device_name": "x"})
        self.assertEqual(limited.status_code, 429)

    def test_rate_limiter_window_slides(self):
        clock = [0.0]
        limiter = RateLimiter(limit=2, window_seconds=10, clock=lambda: clock[0])
        self.assertIsNone(limiter.hit("a"))
        self.assertIsNone(limiter.hit("a"))
        self.assertAlmostEqual(limiter.hit("a"), 10)
        clock[0] = 10
        self.assertIsNone(limiter.hit("a"))

    def test_new_routes_are_in_scope_table(self):
        for path in ("/api/auth/providers", "/api/auth/nonce", "/api/auth/login"):
            self.assertEqual(required_scope("POST", path), PUBLIC)
        self.assertEqual(required_scope("POST", "/api/auth/identities"), SELF)
        self.assertEqual(required_scope("GET", "/server/admin/auth/identities"), "admin")

    def test_login_works_in_enforce_mode_without_a_token(self):
        invite = store.create_invite("friend", ["tasks:read"])
        with patch.dict(os.environ, {"ARIA_AUTH_MODE": "enforce"}):
            self.assertEqual(self.client.get("/api/auth/providers").status_code, 200)
            response = self.login(self.kakao, sub="k-1", invite_code=invite["code"])
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.client.get("/api/auth/identities").status_code, 401)
            listed = self.client.get("/api/auth/identities",
                                     headers={"Authorization": f"Bearer {response.json()['token']}"})
            self.assertEqual(listed.status_code, 200)

    def test_admin_identity_routes_are_local_only(self):
        self.assertEqual(self.client.get("/server/admin/auth/identities").status_code, 403)
        local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 45678))
        self.assertEqual(local.get("/server/admin/auth/identities").json(), {"identities": []})


if __name__ == "__main__":
    unittest.main()
