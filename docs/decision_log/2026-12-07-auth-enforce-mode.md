# 기기 토큰 강제 모드: 미들웨어에서 막고, 사용자는 토큰으로 고정한다

- 날짜: 2026-12-07
- 상태: accepted
- 관련 코드/커밋: PR #12 · `apps/server/device_auth.py`

C안([기기별 토큰 + 범위](2026-12-05-device-scoped-auth.md))의 4단계. 1단계 기록 모드(`ARIA_AUTH_MODE=log`)가 남기던 문제를 `ARIA_AUTH_MODE=enforce`에서 실제로 막는다. **기본값은 계속 `log`**이고, 운영 서버 전환은 [AUTH_CUTOVER_KO.md](../operations/AUTH_CUTOVER_KO.md) 절차대로 사용자가 직접 한다.

## Problem

1단계는 누가 왔는지 알아내기만 하고 막지 않는다. 바깥 요청은 지금도 쿼리·본문의 `user_id`만 바꿔 남의 일정·할 일·기억에 닿는다 (2026-12-05 시험 8개 중 8개).

## Evidence

- `docs/evaluation/2026-12-05-access-scopes-before.json`: 토큰 없이 `user_id`만 바꿔 읽기·쓰기·삭제가 모두 됐다.
- 각 API는 `user_id: str = "default"` 또는 `payload.get("user_id") or "default"`로 사용자를 정한다. 경로마다 고치면 60개가 넘는 함수를 건드려야 하고, 새 경로가 생길 때마다 같은 실수를 할 수 있다.
- 할 일 완료·삭제 같은 id 기반 API는 이미 `user_id`로 소유자를 걸러 "없음"(404)을 돌려준다. 사용자만 바로 잡히면 남의 자원은 저절로 404가 된다.

## Goal

- 토큰 없음·모르는·폐기된·만료된 토큰은 401, 범위 밖은 403, 남의 자원은 404.
- 이 Mac 직접 요청(`is_direct_local_request`)은 지금처럼 통과.
- 401이 Cloudflare 외부 연결 키 문제인지 ARIA 기기 토큰 문제인지 클라이언트가 구분할 수 있게 한다.

## Alternatives

| 안 | 방법 | 장점 | 단점 |
|---|---|---|---|
| 경로마다 의존성 | FastAPI `Depends(current_user)`로 각 API의 `user_id`를 바꿈 | FastAPI다운 방식. 타입이 명확 | 60개 넘는 함수 수정. 새 경로가 빠지면 그대로 뚫림 |
| **미들웨어에서 다시 쓰기** | 토큰이 유효하면 쿼리 `user_id`와 JSON 본문 `user_id`를 토큰 사용자로 덮어씀 | API 코드를 안 고침. 빠뜨릴 경로가 없음 (범위 표 테스트가 모든 경로를 확인) | 요청을 몰래 바꾸는 방식이라 코드만 봐서는 안 보임. JSON이 아닌 본문은 못 바꿈 |
| `user_id`가 다르면 403 | 바꾸지 않고 거절만 | 단순 | `user_id`를 안 보내면 `"default"`(주인)로 가는 문제가 남음 |

## Decision

**미들웨어에서 막고, 유효한 토큰이면 `user_id`를 토큰 사용자로 덮어쓴다.**

- 판정 순서: 이 Mac 직접·공개 경로 → 통과. 돈 관리 전용 토큰 → `finance:*` 경로에서만 통과. 잘못된 토큰 → 401(이유별 코드). 토큰 없음 → 401. 범위 밖 → 403. 범위 표에 없는 경로 → 관리자 기기가 아니면 403 (닫힌 쪽이 기본).
- `user_id`는 **보냈든 안 보냈든** 토큰 사용자로 넣는다. 안 보낸 요청이 `"default"`로 흘러 주인 데이터에 닿는 일을 막기 위해서다.
  - 관리 경로(`admin` 범위)는 바꾸지 않는다. 관리자는 다른 사용자를 지정해야 하는 경우(초대 발급, 기기 목록)가 있다.
- 401·403 응답 모양: `{"detail": 한국어 문장, "error": 기계용 코드, "auth": "device_token"}` + `X-ARIA-Auth-Error` 헤더, 401에는 `WWW-Authenticate: Bearer realm="aria-device"`.
  - 코드: `device_token_missing`, `device_token_invalid`, `device_token_revoked`, `device_token_expired`, `scope_denied`, `admin_required`, `route_not_mapped`, `body_too_large`.
  - Cloudflare Access가 막으면 응답이 서버까지 오지 않고 403·302로 끝난다. 그래서 "401 + `X-ARIA-Auth-Error`"면 기기 토큰 문제, 그 밖의 403·302는 외부 연결 키 문제로 나눌 수 있다. 문장에도 "외부 연결 키(Cloudflare) 문제가 아니라 ARIA 기기 토큰 문제"라고 적었다.
- JSON 본문이 1MB를 넘어 사용자를 확인할 수 없으면 enforce에서는 413으로 거절한다 (확인 못 한 채 통과시키지 않는다).

### log 모드에서도 `user_id`를 고정할까? → 안 한다

- log 모드의 약속은 "동작을 바꾸지 않고 기록만"이다. 아이폰 앱에 설정된 사용자 ID와 초대 코드의 사용자가 다르면, log에서 고정하는 순간 화면의 데이터가 통째로 바뀐다.
- 대신 log는 `user_mismatch`를 기록한다. 전환 절차에서 이 기록이 0건인지 확인한 뒤 enforce로 바꾼다. 그러면 enforce에서 고정해도 실제로 바뀌는 것이 없다.

## Trade-offs

- 요청을 미들웨어가 다시 쓰므로, API 함수만 읽으면 `user_id`가 어디서 오는지 헷갈릴 수 있다. 모듈 설명과 이 문서, `EnforceModeTests`로 남긴다. 나중에 사용자 수가 늘면 경로별 의존성으로 옮길 수 있다 (그때도 미들웨어 판정은 그대로 둔다).
- JSON·쿼리가 아닌 곳(폼, 경로 조각)의 `user_id`는 고치지 않는다. 지금 그런 경로는 없다.
- 아이폰 앱은 아직 401·403을 모두 "외부 연결 키 확인" 문구로 보여 준다. 서버가 구분 정보를 주지만 앱이 읽는 것은 후속 작업이다.

## Remaining Risks

- 서버가 Docker 안에서 돌면 맥미니 자신이 보내는 요청도 "이 Mac 직접 요청"이 아니게 된다. 전환 전 로그에서 `missing_token`이 0건인지로 확인한다.
- 대화가 도구(스마트플러그·백업 등)를 부를 때 누구 권한으로 실행하는지는 5단계에서 다룬다.
- 결과: [2026-12-07-access-scopes-after.json](../evaluation/2026-12-07-access-scopes-after.json) — 토큰 없음·다른 사용자 아이폰·PC 토큰으로 24개 시험 중 0개 뚫림.

## 예상 면접 질문

- Q. 인증을 각 API에 의존성으로 넣지 않고 미들웨어에서 처리했다. 장단점은? 어떤 조건이면 의존성 방식으로 옮기겠나?
- Q. 남의 자원에 접근하면 403이 아니라 404를 돌려준 이유는?
- Q. 기록 모드(log)에서 강제 모드(enforce)로 바꾸는 과정에서 서비스가 끊기지 않게 하려면 무엇을 확인해야 하나?
