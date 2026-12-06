# 기기별 권한 범위 (설계)

2026-12-04 작성, 상태: **제안 (구현 전)**. "Cloudflare를 통과했으면 나"라는 지금 구조를 요청마다 누가·무엇을 하는지 확인하는 구조로 바꾸는 계획이다.
코드를 읽고 정리했다(`codex/repository-cleanup` `8bb3eec` 기준). 실제로 공격해 보지는 않았다. 관련 문서: [변경 알림](CHANGE_STREAM_KO.md), 바탕화면 쪽은 still-focus-desktop `docs/aria-sync.md`.

> **공개 금지.** 아직 고치지 않은 약점이 들어 있다. 다 고치고 검증한 뒤 `docs/portfolio/case_studies/`에 공개용으로 다시 쓴다.

## 왜 바꾸나

ARIA는 "맥미니 한 대, 사용자는 나 혼자"로 시작했다. 서버는 맥미니 안(loopback)에서만 열리고 바깥 출입은 Cloudflare Access가 막는다.
그래서 문 앞 경비만 있고 건물 안에는 검사가 없다. 혼자 쓸 때는 맞지만, 기기(아이폰·바탕화면 PC)와 사람(친구 2명 예정)이 늘면 깨진다.

| 문제 | 비유 | 결과 |
|---|---|---|
| 사용자를 클라이언트가 정한다 | 이름표를 스스로 써 붙임 | `user_id`만 바꾸면 남의 일정·기억·대화에 닿는다 |
| 출입증에 등급이 없다 | 아이폰·PC 출입증이 같은 문을 다 연다 | PC 토큰 하나가 새면 관리·지출을 뺀 모든 API가 열린다 |
| 대화가 만능 열쇠다 | 비서에게 말만 하면 아무 방이나 열어 줌 | `/server/assistant`로 스마트플러그·볼륨·백업까지 부를 수 있다 |

걱정하는 경우: PC 악성코드(바탕화면은 토큰을 DPAPI로 암호화하지만 같은 Windows 계정의 프로그램은 풀 수 있다), 클라이언트 버그로 인한 대량 삭제, 친구의 `user_id` 바꿔치기.

## 지금 상태 (코드 근거)

- `main.py`의 `/server/assistant/respond`·`/stream`: `user_id = str(payload.get("user_id") or "default")`. 클라이언트가 보낸 값을 그대로 쓴다.
- `security.py`의 `is_local_management_path`: 바깥에서 막는 것은 `/docs`·`/openapi.json`·`/server/maintenance`·`/server/admin` 등 관리 경로뿐이다. 지출은 `ARIA_FINANCE_API_TOKEN`이 따로 막는다.
- `security.py`의 `is_direct_local_request`는 `cf-access-jwt-assertion` 헤더가 **있는지만** 보고 직접 로컬 요청을 가른다. 헤더 안의 누가 왔는지는 보지 않는다.
- 배포된 `main`(`da58958`)과 그 뒤 브랜치에는 앱 API 인증이 없다. Bearer 토큰 인증(`apps/server/auth.py`)은 `codex/organize-aria-features`(`2878a37`)에만 있고, 두 갈래는 서로의 조상이 아니다.
- 2026-12-04 바탕화면 PC가 Cloudflare 서비스 토큰(정책 `ARIA PC only`)으로 붙었고 **범위 제한 없이 쓰기까지** 들어갔다: 할 일 추가·완료·삭제·되살리기, 일정 추가, 영양제 목록·체크 (still-focus-desktop `Aria.cs`의 `Change`).

## 실제 서비스의 원칙

1. **인증(누구냐)과 권한(무엇을 해도 되냐)을 따로 본다.** Cloudflare는 첫 겹일 뿐이고 서버가 요청마다 다시 확인한다 (제로 트러스트).
2. **사용자는 서버가 토큰에서 꺼낸다.** 클라이언트가 보낸 `user_id`는 쓰지 않는다.
3. **기기마다 토큰, 토큰마다 범위(scope).** 새도 그 범위에서만 피해가 나고 그 기기만 끊는다. 짧은 수명 토큰 + 갱신 토큰.
4. **AI 비서는 도구를 부를 때도 권한을 확인한다.** 대화를 보낸 토큰의 권한으로 도구를 실행한다 (confused deputy 방지).
5. **위험한 작업은 관리자만, 재확인 후에.**
6. **되돌릴 수 있게.** 휴지통 표시, 감사 기록(누가·언제·무엇을), 토큰별 요청 제한.

## 목표 구조

| 겹 | 지금 | 바꾼 뒤 |
|---|---|---|
| 문 앞 | Cloudflare Access (있음) | 그대로 |
| 신분 | 쿼리·본문의 `user_id` | 기기 토큰에서 서버가 꺼냄. 등록은 일회용 초대 코드 |
| 범위 | 없음 | 토큰마다 허용 범위. 예: PC = 일정·할 일 읽기/쓰기, 목표 체크, 알람 읽기, 변경 알림. 기억·지출·집 기기·관리는 없음 |
| 대화 속 도구 | 누구든 모든 도구 | 대화를 보낸 토큰의 범위로만. 집 기기·서버 명령은 관리자만, 한 번 더 확인 |
| 되돌리기 | 삭제하면 행이 바로 사라짐 | 휴지통 표시, 감사 기록, 토큰별 요청 제한 |

## 여러 사람용 리팩토링 순서

2026-12-04 회의 결정 (still-focus-desktop `docs/aria-sync.md` 10장).

| 순서 | 부분 | 지금 | 고친 뒤 |
|---|---|---|---|
| 1 | 기기 등록 | 암호 하나로 아무 계정·관리자 등록 | 한 번만 쓰는 초대 코드. 사용자 고정, 관리자 불가 |
| 1 | 집 기기·서버 명령 | 대화로 쓰는 스마트플러그·볼륨·백업·진단에 관리자 검사 없음 | 관리자만 |
| 1 | 집 주소·장소 기억 | 파일 하나를 공유 | 사용자별 DB |
| 2 | AI 답변 재사용 (`qa_cache`) | 사용자 구분 없음 | 사용자별. 기존 것은 비움 |
| 2 | 프로필 | 파일 하나를 공유 | 사용자별 |
| 2 | 대화 상태 | 클라이언트가 보낸 `session_id`로 찾음 | 사용자 + `session_id` |
| 3 | 요청·비용 | 로그인 전 제한은 IP 기준, GPT 한도 못 찾음 | 사용자별 제한과 GPT 하루 한도 |
| 3 | 메모·구독 (`feat/desk-sync`) | 처음 만드는 중 | 처음부터 주인 저장, 읽기·쓰기 모두 검사 |
| 3 | 탈퇴 | 확인 안 함 | 사용자 데이터 모두 삭제 |

**1순위가 끝나기 전에는 친구에게 열지 않는다.** 3순위까지 마치고 초대한다.

## 가는 길

| 안 | 방법 | 장점 | 한계 |
|---|---|---|---|
| A. Cloudflare에서 경로로 나누기 | Access 애플리케이션을 경로별로 만들어 PC 토큰은 쓰는 경로만 허용 | 서버 수정 없음 | 메서드(읽기·삭제)를 구분 못 함. 경로가 늘 때마다 대시보드를 고친다 |
| B. 서버가 Cloudflare 토큰을 알아보기 | `Cf-Access-Jwt-Assertion`을 팀 인증서로 검증하고 서비스 토큰 ID를 읽는다. PC 토큰이면 허용 목록(메서드 + 경로)만 통과, `user_id`는 토큰에 고정 | 미들웨어 하나로 지금 바로 범위를 좁힌다 | Cloudflare 서비스 토큰에 묶인다. 사용자·기기 등록은 해결 못 함 |
| C. 기기별 ARIA 토큰 + 범위 | 위 목표 구조 전체. 초대 코드로 기기 등록, 토큰에 사용자·범위·역할 | 근본 해결. 친구에게 열 때 필수 | 서버·아이폰·바탕화면 모두 바뀐다 |

**제안: B를 임시로 먼저, 친구에게 열기 전 C.** A는 필요하면 보조로 더한다. B는 C로 옮기면 걷어 낸다.
허용 목록은 바탕화면 기능이 늘 때마다 서버도 같이 고쳐야 하지만, 무엇이 열려 있는지 한눈에 보인다.

### B안 PC 허용 목록

2026-12-04 still-focus-desktop `Aria.cs`가 부르는 것:
`GET /api/events`, `GET /api/tasks`, `GET /api/goals`, `POST /api/tasks`, `PATCH /api/tasks/{id}/done`, `DELETE /api/tasks/{id}`, `POST /api/events`, `PATCH /api/goals/{id}`, `POST /api/goals/{id}/checkins`.

- `feat/desk-sync`가 배포되면: `GET /api/notes`, `PUT /api/notes/{key}`, `GET /api/subscriptions`, `PUT`·`DELETE /api/subscriptions/{uuid}`.
- 메모 → 일정 연결(2026-12-07): `GET /api/notes/{key}/schedule`(미리보기, `desk:read`), `POST /api/notes/{key}/schedule`(등록, `desk:write` + 일정이면 `events:write`·할 일이면 `tasks:write`), `POST /api/notes/{key}/append`(덧붙이기, `desk:write`). PC 묶음에 이미 모두 있다.
- 기능이 생길 때: `GET /api/alarms`·`GET /api/mobile/reminders`(알람), `GET /api/changes/stream`(변경 알림), `/server/assistant/*`·음성 API(음성 대화).

## 확인할 것

- B안은 서비스 토큰 JWT에 토큰 ID(`common_name`)가 들어 있다는 전제다. 실제 요청의 JWT를 풀어 보고 확정한다.
- 맥미니에 어느 갈래(인증 있음/없음)가 배포돼 있는지 확인하지 못했다. 바탕화면이 ARIA 토큰 없이 통과했으므로 인증 없는 쪽으로 보인다.
- `tests/test_api_auth_contract.py`는 인증 갈래(`codex/organize-aria-features`)에만 있다. 2026-12-05 그 갈래에서 돌려 10개 모두 통과했다. 토큰의 사용자가 `user_id`보다 우선하고, 남의 자원 변경은 404로 숨긴다. 다만 부트스트랩 토큰 하나로 아무 사용자·관리자 기기를 등록하는 문제(1순위 "기기 등록")는 그 갈래에도 남아 있다.

## 포트폴리오 기록

다 고친 뒤 공개용으로 쓰기 위해 지금부터 모은다. 토큰 값·도메인·내부 주소·사용자 ID는 적지 않고 경로·응답 코드만 남긴다.
검증 결과는 다른 작업처럼 `docs/evaluation/YYYY-MM-DD-access-scopes*.json`으로 남긴다.

**주제:** 혼자 쓰던 AI 비서를 여러 사람·여러 기기가 안전하게 쓰도록 — "문 앞 검사"에서 "요청마다 권한 확인"으로.

**이야깃거리**
- 흔한 출발점(Cloudflare 뒤라 괜찮다) → 실무 구조(기기 토큰·범위·관리자 역할)로 옮긴 과정.
- AI 비서 특유의 문제: 대화가 도구를 부를 때 누구 권한으로 실행하나 (confused deputy).
- 근거 있는 설계 판단: SSE vs WebSocket, 코드 대신 DB 트리거([변경 알림](CHANGE_STREAM_KO.md)), B안(임시) → C안(근본).

**모을 증거**
- [ ] 바꾸기 전: PC 토큰으로 닿는 범위, `user_id` 바꿔치기가 되는지 직접 시험한 결과 — `user_id` 바꿔치기는 확인함(테스트 환경, 8개 중 8개 뚫림). 실제 PC 토큰으로 닿는 범위는 남음
- [ ] 위협 시나리오 표 (토큰 유출, 버그로 대량 삭제, 친구 간 접근, 대화로 집 기기 조작)
- [ ] 자동 테스트: "A가 B의 일정·기억·대화에 못 닿는다", "PC 토큰으로 스마트플러그를 못 켠다", "범위 밖 경로는 403"
- [ ] 전후 표 (위 목표 구조)와 구조 그림
- [ ] 숫자: 범위 밖으로 열린 경로 수(전 → 후), 변경 반영 지연(최대 60초 → 측정값)

### 진행 기록

작업할 때마다 한 줄: 날짜 · 한 일 · 증거 위치.

| 날짜 | 한 일 | 증거 |
|---|---|---|
| 2026-12-04 | 지금 권한 구조를 코드로 분석, 목표 구조와 A·B·C안 정리 | 이 문서 |
| 2026-12-04 | 변경 알림을 SSE + DB 트리거로 설계 | [CHANGE_STREAM_KO.md](CHANGE_STREAM_KO.md) |
| 2026-12-04 | 바탕화면 쓰기가 범위 제한 없이 먼저 들어감 ("바꾸기 전" 상태. "쓰기 전에 범위를 정한다"던 계획과 다르게 진행됨) | "지금 상태", still-focus-desktop `Aria.cs` |
| 2026-12-05 | 바꾸기 전 시험: 지금 갈래(`8bb3eec`)에서 바깥 요청이 `user_id`만 바꿔 남의 일정·할 일·기억을 읽기·쓰기·삭제(기억 전부 지우기 포함) → 8개 중 8개 뚫림. 인증 갈래(`2878a37`) 계약 테스트 10개 통과 | [`docs/evaluation/2026-12-05-access-scopes-before.json`](evaluation/2026-12-05-access-scopes-before.json), 시험 스크립트는 같은 이름 폴더 |
| 2026-12-05 | C안 1단계(서버, 기록 모드): 기기 토큰·일회용 초대 코드 저장소, 등록·폐기 API, 범위 표, `ARIA_AUTH_MODE=log` 미들웨어. 아직 막지 않음 | [결정](decision_log/2026-12-05-device-token-storage-and-invites.md), `tests/test_device_auth.py` |
| 2026-12-07 | C안 4단계(서버, 강제 모드): `ARIA_AUTH_MODE=enforce`에서 401/403, 토큰 사용자로 `user_id` 고정, 오류 코드로 Cloudflare 문제와 구분. 바꿔치기 재시험 24개 중 0개 뚫림. 기본값은 아직 `log` | [결정](decision_log/2026-12-07-auth-enforce-mode.md), [`after.json`](evaluation/2026-12-07-access-scopes-after.json), [전환 절차](operations/AUTH_CUTOVER_KO.md) |
| 2026-12-07 | C안 5단계: 대화 도구를 보낸 기기의 권한으로 실행(집 기기·서버 명령은 관리자만), 이 Mac에서만 관리자로 올리기, 집 위치·장소 기억을 사용자별 테이블로. 1순위 완료 | [결정](decision_log/2026-12-07-tool-permissions-and-per-user-places.md), `tests/test_auth_admin_and_places.py` |
