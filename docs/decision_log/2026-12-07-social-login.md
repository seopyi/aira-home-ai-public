# 구글·카카오 로그인으로 기기 토큰을 발급한다

- 날짜: 2026-12-07
- 상태: accepted
- 관련 코드/커밋: Issue #22 · `apps/server/oidc.py`, `apps/server/social_login.py`, `apps/server/rate_limit.py`, `aria_core/db/auth_identities.py`, `aria_core/db/schema.sql`(`auth_identities`, `auth_login_nonces`)

[기기별 토큰 + 범위(C안)](2026-12-05-device-scoped-auth.md)와 [일회용 초대 코드](2026-12-05-device-token-storage-and-invites.md) 위에 "로그인해서 기기 토큰 받기" 길을 하나 더 낸다. 기기 토큰·범위·log/enforce는 그대로 쓰고, **토큰을 받는 방법만** 늘린다.

## Problem

- 아이폰 하나를 연결하려면 (1) Cloudflare 출입 키 입력 (2) 맥미니 터미널에서 `curl`로 초대 코드 발급 (3) 다시 `curl`로 관리자 승격이 필요하다 ([AUTH_CUTOVER_KO.md](../operations/AUTH_CUTOVER_KO.md) 1·4-1절). 주인도 쓰기 힘들고, 친구 몇 명(TestFlight)에게 열 수 없다.
- 목표는 앱 API에서 Cloudflare Access를 빼고 ARIA 로그인만으로 지키는 것이다. 그러려면 "이 사람이 누구인지"를 서버가 직접 확인할 수 있어야 한다.

## Evidence

- 초대 코드 발급·관리자 승격은 `/server/admin/...`이라 이 Mac에서 직접 온 요청만 된다 (`apps/server/auth_scopes.py` `FIXED_PREFIXES`, `apps/server/security.py:74`). 아이폰에서는 할 수 없다.
- 이 서버 venv에는 JWT 라이브러리가 없었다 (`ModuleNotFoundError: No module named 'jwt'`, 2026-12-07).

## Goal

- 앱에서 구글·카카오 중 하나로 로그인하면 기존 `auth_devices` 기기 토큰을 받는다 (원문 1회 반환, 해시 저장 그대로).
- 아무나 가입할 수 없다. 주인은 설정으로, 그 밖은 일회용 초대 코드로만.
- 앱이 보낸 이메일·이름은 믿지 않는다. 검증된 ID 토큰의 `sub`만 신원.
- 테스트는 외부 네트워크 없이 돈다.
- Apple 로그인(앱스토어 출시 때 필요)을 나중에 붙이기 쉬워야 한다.

## Requirements

- 서명·`iss`·`aud`·`exp`·`nonce`를 모두 확인. 공개 키(JWKS)는 캐시.
- 한 사용자가 구글·카카오를 둘 다 연결할 수 있다. 이메일을 키로 쓰지 않는다.
- 로그인·등록 경로에 IP별 요청 횟수 제한.
- 클라이언트 ID가 없는 공급자는 앱에 버튼이 안 보인다.
- Cloudflare Access 제거·enforce 전환·운영 서버 환경 변수 수정은 이번 범위가 아니다.

## Alternatives

### 1) 앱이 서버에 무엇을 보내나

| 안 | 방법 | 판단 |
|---|---|---|
| 액세스 토큰 | 앱이 받은 액세스 토큰을 서버가 공급자 사용자 정보 API로 조회 | 액세스 토큰은 "API를 부를 권한"이지 "누구인지"의 증명이 아니다. 다른 앱용으로 받은 토큰도 조회는 된다(aud 확인 불가). 로그인마다 외부 호출 |
| 인가 코드 + 서버가 교환 | 앱은 code만, 서버가 client secret으로 토큰 교환 | 웹 서버형 흐름. iOS 공개 클라이언트에서는 비밀값이 필요 없고, 서버가 리디렉트 URI를 가져야 해서 복잡 |
| **ID 토큰(OIDC)** | 앱이 받은 ID 토큰(JWT)을 서버가 공급자 공개 키로 직접 검증 | 서명·aud·nonce를 서버가 오프라인으로 확인. 구글·카카오·Apple 모두 같은 방식 |

### 2) 서명 검증 도구

| 안 | 판단 |
|---|---|
| 직접 구현(RSA 수학) | 보안 코드를 손으로 짜는 것은 피한다 |
| `python-jose` / `authlib` | 기능은 많지만 필요한 것보다 크다 |
| **`PyJWT[crypto]`** | 가장 널리 쓰이고 `PyJWK`·`decode(audience, issuer, leeway)`로 필요한 것이 다 있다. `cryptography`를 같이 설치 |

PyJWT의 `PyJWKClient`(자체 JWKS 캐시)는 쓰지 않았다. 네트워크 함수를 바꿔 끼우기 어려워 테스트가 외부 호출 없이 돌기 힘들고, "모르는 kid면 다시 받기"의 최소 간격을 직접 정하고 싶었다. 그래서 JWKS 캐시만 직접 만들었다(`oidc.JwksCache`, 받는 함수·시계를 주입).

### 3) nonce를 누가 만드나

| 안 | 판단 |
|---|---|
| 앱이 만들고 같이 보냄 | 토큰과 nonce를 같이 훔치면 다시 보낼 수 있다. 서버는 그 nonce가 이번 로그인용인지 모른다 |
| **서버가 만들고 한 번 쓰면 지움** | `POST /api/auth/nonce` → 10분, 1회. 로그인 때 토큰의 `nonce`가 서버가 낸 값과 같아야 하고, 쓰면 지운다. 재전송이 막힌다. 실패해도 지운다 |

### 4) 가입 통제 (처음 보는 신원)

| 안 | 장점 | 단점 |
|---|---|---|
| 허용 이메일 목록만 | 설정 한 줄 | 카카오 ID 토큰에는 `email_verified`가 없어 이메일을 믿을 수 없다. 친구를 받을 때마다 서버 설정을 바꿔야 함 |
| 첫 로그인한 사람이 주인 | 설정 없음 | 서버를 처음 열 때 남이 먼저 로그인하면 끝. 탈락 |
| 이 Mac에서 연결 코드 발급 | 이메일 무관 | 다시 터미널 curl. 이번에 없애려는 불편 |
| **주인 = 설정, 그 밖 = 초대 코드** | 주인은 `.env` 한 번이면 끝. 친구는 이미 있는 초대 코드를 그대로 씀 | 친구 초대는 아직 Mac에서 코드 발급이 필요(관리자 앱 화면은 후속) |

## Decision

**검증** (`apps/server/oidc.py`)
- 공급자 표 `PROVIDER_SPECS`: 구글(`iss` = `https://accounts.google.com`·`accounts.google.com`, JWKS `googleapis.com/oauth2/v3/certs`), 카카오(`iss` = `https://kauth.kakao.com`, JWKS `kauth.kakao.com/.well-known/jwks.json`).
- `aud`는 환경 변수 `ARIA_GOOGLE_CLIENT_IDS` / `ARIA_KAKAO_APP_KEYS`(쉼표로 여러 개). 비어 있으면 그 공급자는 꺼지고 `GET /api/auth/providers`에서 빠진다.
- 알고리즘은 RS256만. 머리의 `alg`를 서명 확인 **전에** 본다(`none`, HS256 혼동 공격 차단). 시계 차이 60초 허용. `iss`·`aud`·`sub`·`exp`·`iat` 필수.
- JWKS 캐시: 6시간. 모르는 `kid`가 오면 다시 받되 60초에 한 번까지(위조 토큰으로 공급자를 두드리지 못하게). 받기 실패는 500이 아니라 로그인 실패(401).

**신원** (`auth_identities`)
- 키 = (공급자, `sub`). 행에 `user_id`·`role`·`scopes`·`linked_via`(owner|invite|link)를 둔다. 로그인하면 이 값으로 `auth_devices` 행을 만든다.
- 이메일은 저장하지 않는다. 주인 확인에 한 번 쓰고 버린다.

**가입 통제** (`apps/server/social_login.py`)
- 이미 연결된 신원 → 그 사용자·역할·범위로 토큰 발급.
- 주인: `ARIA_OWNER_IDENTITIES=google:<sub>,kakao:<sub>`에 있거나, `ARIA_OWNER_EMAILS`의 이메일이 **구글이 확인한(`email_verified=true`)** 이메일이면 `ARIA_OWNER_USER_ID`(기본 `default`) + 관리자 + 사용자 범위 전부(`iphone` 묶음과 같음)로 연결. 관리자 승격 curl이 필요 없어진다.
- 그 밖: `invite_code`를 같이 내야 한다. 초대 코드 사용·신원 연결·토큰 발급을 한 트랜잭션에서 한다. 없으면 403 `signup_requires_invite`, 그 `sub`는 이 Mac 로그에만 남긴다(카카오 주인 설정에 쓰게).
- 공급자 추가 연결: 로그인한 기기가 `POST /api/auth/identities`(토큰 필요)로 다른 공급자의 ID 토큰을 내면 그 기기의 사용자·역할·범위로 연결. 주인이 구글로 들어온 뒤 카카오도 붙이는 길이고, 초대 코드로 등록했던 기존 기기도 이 길로 로그인 계정을 붙일 수 있다.

**횟수 제한** (`apps/server/rate_limit.py`)
- 메모리, IP별 5분 창: 로그인·등록·연결 10회, nonce 30회. 넘으면 429 + `Retry-After`.
- IP는 `CF-Connecting-IP`를 먼저 본다. 터널을 거치면 모든 요청이 127.0.0.1에서 오기 때문이다.

**경로 표**: `/api/auth/providers`·`/nonce`·`/login`은 `PUBLIC`, `/api/auth/identities`는 `SELF`, 관리용 `/server/admin/auth/identities`는 기존 `ADMIN` 접두어.

**Apple 대비**: 공급자는 표 한 줄(발급자·JWKS·aud 환경 변수)이다. Apple은 `iss` = `https://appleid.apple.com`, `aud` = 번들 ID, 그리고 nonce를 SHA-256으로 해시해 넣는 점만 다르다(그때 `ProviderSpec`에 해시 여부를 더한다).

## Trade-offs

- **주인 이메일은 구글에서만 통한다.** 카카오만 쓰는 주인은 한 번 로그인해서 거절 로그의 `sub`를 `ARIA_OWNER_IDENTITIES`에 넣거나, 구글로 먼저 들어온 뒤 카카오를 연결해야 한다.
- **친구 초대는 아직 Mac에서 curl.** 관리자 기기에서 초대 코드를 만드는 앱 화면은 후속이다.
- **기기 행과 신원 행을 잇는 열이 없다.** `auth_devices`에 열을 더하려면 운영 DB 마이그레이션이 필요해 이번에는 하지 않았다. 신원을 막아도(`DELETE /server/admin/auth/identities/{id}`) 이미 받은 토큰은 사용자별 기기 목록에서 따로 폐기해야 한다.
- **설정을 지워도 주인 연결은 남는다.** 처음 연결할 때만 설정을 본다. 되돌리려면 신원을 막는다.
- **횟수 제한은 메모리.** 재시작하면 초기화되고, 여러 프로세스로 띄우면 프로세스마다 따로 센다(지금은 하나).
- 의존성 2개 추가(PyJWT, cryptography).
- PostgreSQL에서 같은 신원이 동시에 처음 로그인하면 UNIQUE 위반이 500으로 보일 수 있다(SQLite는 `BEGIN IMMEDIATE`로 순서가 정해진다).

## User Contribution

- 문제 제기: 아이폰 하나 연결에도 출입 키·curl·관리자 승격이 필요해 쓰기 힘들다.
- 방향: 구글·카카오 선택 로그인, 이메일이 아닌 `sub`, 아무나 가입 불가(초대 코드), 나중에 친구 → Cloudflare Access 제거.
- 범위: Apple은 이번에 안 넣되 붙이기 쉽게, 운영 서버는 건드리지 않음, PR·병합까지 진행 허락.

## AI Assistance

- nonce를 서버 발급·1회용으로 정함, 주인 판정을 "구글 확인 이메일 또는 명시한 sub"로 정함, JWKS 캐시·횟수 제한 구현, 가짜 RSA 키로 도는 테스트 작성, 이 기록 작성.

## Implementation

- 저장: `aria_core/db/auth_identities.py`(신원·nonce), `device_auth._insert_device`로 기기 행 만들기를 초대 등록과 함께 쓴다.
- API: `GET /api/auth/providers`, `POST /api/auth/nonce`, `POST /api/auth/login`, `GET|POST /api/auth/identities`, `GET /server/admin/auth/identities`, `DELETE /server/admin/auth/identities/{id}`.
- 기존 `POST /api/auth/register`에도 같은 횟수 제한.

## Verification

2026-12-07, macOS(맥미니), 이 저장소 `.venv` Python 3.12.14, PyJWT 2.15.1, cryptography 51.0.1, 브랜치 `feat/social-login-server`.

- `python -m unittest tests.test_social_login` → 27개 통과. 로컬 RSA 키로 만든 가짜 JWKS·토큰으로:
  서명 위조(같은 kid·다른 키), 다른 `aud`, 다른 `iss`, 만료(60초 넘음/안 넘음), `nonce` 불일치·없음, `alg: none`·HS256,
  꺼진 공급자, JWKS 캐시·키 교체·받기 실패, 초대 없는 가입 거부(행이 안 생김), 초대 가입 후 재로그인·초대 재사용 거부,
  주인 연결(구글 확인 이메일만, 카카오 이메일은 거부), 카카오 주인 sub 설정, 신원 두 개 연결, 남의 신원 연결 409,
  nonce 재전송·앱이 지어낸 nonce 거부, 막힌 신원, 횟수 제한(429·다른 IP 따로), enforce 모드에서 토큰 없이 로그인.
- `python -m unittest discover -s tests` → 873개 통과(기존 846 + 새 27).
- `python -m compileall -q aria_core apps db tests` 통과.

확인하지 못한 것:
- 실제 구글·카카오 키로 받은 ID 토큰 검증(콘솔에 앱이 아직 없다). 특히 카카오 네이티브 앱 키로 받은 토큰의 `aud` 값.
- 실제 JWKS 주소에서 받아 오기(테스트는 네트워크를 부르지 않는다).
- 운영 서버 반영(환경 변수·재시작은 이번 범위 밖).

## Remaining Risks

- 친구용 초대 코드를 앱에서 만드는 관리자 화면이 없다.
- Cloudflare Access를 빼기 전에 enforce를 켜야 한다. 지금 `log` 모드에서는 로그인 없이도 API가 열린다.
- 기기 토큰 갱신(refresh)은 없다. 180일 뒤에는 다시 로그인한다.
