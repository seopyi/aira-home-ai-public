# 대화 도구는 보낸 기기의 권한으로, 집 위치·장소 기억은 사용자별 DB로

- 날짜: 2026-12-07
- 상태: accepted
- 관련 코드/커밋: PR #14

C안([기기별 토큰 + 범위](2026-12-05-device-scoped-auth.md))의 5단계. [ACCESS_SCOPES_KO.md](../ACCESS_SCOPES_KO.md) "여러 사람용 리팩토링 순서" 1순위 중 남은 두 가지(집 기기·서버 명령, 집 주소·장소 기억)를 끝낸다. 4단계 [강제 모드](2026-12-07-auth-enforce-mode.md) 위에 올라간다.

## Problem

1. **대화로 관리자 기능을 빌려 쓸 수 있다 (confused deputy).** `/server/assistant/respond`는 `assistant:use` 범위만 있으면 열린다. 그런데 서버는 대화 속 "불 켜줘", "지금 백업해 줘", "서버 진단"을 서버 자신의 권한으로 실행한다. 관리 경로(`/server/maintenance`)는 이 Mac에서만 열리는데, 같은 일을 대화로 부탁하면 밖에서도 된다.
2. **집 위치를 모두가 공유한다.** `home_location.json` 파일 하나라서 친구가 "우리 집은 부산이야"라고 말하면 주인의 날씨·출발 시간 기준이 부산으로 바뀐다. 장소 기억(`place_memory.json`)은 사용자 키가 있지만 파일 하나를 통째로 읽고 쓴다.

## Evidence

- 도구가 불리는 길이 세 갈래다: 정규식 의도(`tapo_on`, `backup_now` …), LLM 도구 호출(`_execute_tool`의 `smart_plug`, `set_volume` …), 외출·취침 브리핑이 몰래 켜는 `_tapo_trigger_async`. 한 곳만 막으면 다른 길로 통한다.
- 4단계까지는 기기 토큰이 있어도 대화 안의 도구 실행에는 아무 정보가 넘어가지 않았다.
- `aria_core/location.py`의 `save_home_location()`·`load_home_location()`에는 `user_id` 인자가 없었다.

## Goal

- 집 기기(스마트플러그·음악·볼륨)와 서버 명령(백업·진단·런타임 상태)은 관리자 기기 또는 이 Mac 직접 요청만.
- 그 밖의 도구도 대화를 보낸 기기의 범위로만 (예: PC 토큰은 대화로도 알람을 못 만든다).
- 초대 코드로는 여전히 관리자를 만들 수 없다.
- 집 위치·장소 기억은 사용자마다 따로, 기존 파일 데이터는 잃지 않는다.

## Alternatives

### 도구 권한

| 안 | 방법 | 장점 | 단점 |
|---|---|---|---|
| 인자로 넘기기 | `respond_to_user_text(..., caller=)`부터 모든 핸들러까지 인자 추가 | 흐름이 코드에 다 보임 | 핸들러 수십 개의 서명을 바꿔야 함. 하나 빠지면 뚫림 |
| **컨텍스트 변수 + 핸들러 데코레이터** | 미들웨어가 요청자를 `ContextVar`에 두고, 관리자 도구 핸들러에 `@admin_tool` | 핸들러 서명 그대로. 세 갈래 길이 같은 핸들러를 부르므로 핸들러에서 막으면 다 막힘 | 숨은 전역 상태처럼 보임. 스레드로 넘어가는지 확인이 필요 |
| 의도 분류기 앞단에서 막기 | 문장을 보고 관리자 의도면 거절 | 한 곳 | 정규식·LLM·외출 브리핑이 각자 판단해서 빠지는 길이 생김 |

### 관리자 기기 만들기

| 안 | 장점 | 단점 |
|---|---|---|
| 초대 코드에 `role=admin` 허용 | 간단 | 코드가 새면 관리자 기기를 누구나 만듦 (1단계에서 막은 구멍) |
| **등록 뒤 이 Mac에서 역할 올리기** (`PUT /server/admin/auth/devices/{id}/role`) | 초대 코드 경로는 그대로 닫혀 있음. 이 Mac 앞에 있어야만 가능 | 주인이 맥미니에서 명령을 한 번 더 쳐야 함 |

### 집·장소 저장

| 안 | 장점 | 단점 |
|---|---|---|
| 파일을 사용자별로 나눔 (`home_location.<user>.json`) | 변경 적음 | 파일 이름에 사용자 ID가 들어가 경로 조작 걱정, 백업·탈퇴 처리가 따로 |
| **DB 테이블** (`user_home_locations`, `user_places`) | 다른 데이터처럼 백업·탈퇴(3순위)에 함께 묶임. SQLite·PostgreSQL 둘 다 `ON CONFLICT`로 같은 코드 | 마이그레이션 필요 |

## Decision

- **요청자 전달**: `DeviceAuthMiddleware`가 요청마다 `Caller`(principal, 관리자 여부, 범위, 기기 ID)를 `ContextVar`에 넣고 요청이 끝나면 되돌린다. HTTP 밖(알람 워커·스케줄러)은 기본값 `SYSTEM`(서버 자신).
  - Starlette는 동기 엔드포인트와 스트리밍 응답을 스레드 풀에서 돌리는데, anyio가 컨텍스트를 복사해 넘긴다. 실제 `/server/assistant/respond` 경로로 테스트해 확인했다.
- **관리자 도구**: 스마트플러그 켜기·끄기·상태, 음악 재생·멈춤·다시·끄기, 볼륨, 백업 실행·상태, 서버 진단, 런타임 상태 핸들러에 `@admin_tool`. LLM 도구(`smart_plug`, `set_volume`, `play_music`, `music_control`)와 외출·취침 때 기기 제어도 같은 검사. 관리자 = 이 Mac 직접 요청 또는 `role=admin` 기기.
- **일반 도구 범위**: `add_event`→`events:write`, `add_task`→`tasks:write`, `set_alarm`→`alarms:write`, `add_routine`→`routines:write`, `get_today_briefing`→`plan:read`, 장보기 보기/바꾸기→`shopping:read`/`shopping:write`.
- **모드**: log는 `auth[log] tool_admin_denied tool=... needs=admin`만 남기고 실행, enforce는 "집 기기와 서버 명령은 관리자 기기나 이 Mac에서만 쓸 수 있어요."로 거절. off와 HTTP 밖은 검사하지 않는다.
- **관리자 기기**: 초대 코드로는 계속 불가(테스트로 다시 확인). 등록된 기기만 이 Mac에서 `PUT .../role {"role":"admin"}`으로 올린다. 폐기된 기기는 바꿀 수 없다.
- **집·장소**: 위치 함수에 `user_id` 인자를 더했다. 생략하면 소유자(`ARIA_OWNER_USER_ID`, 기본 `default`). `HOME_ADDRESS`·`KMA_NX/NY` 환경 변수는 소유자의 기본값이라 다른 사용자에게는 돌려주지 않는다. `init_db`가 기존 집 파일을 소유자에게, 장소 파일은 안의 사용자 키 그대로 한 번 옮긴다. 이미 DB에 있으면 덮어쓰지 않고, 파일은 지우지 않는다.

## Trade-offs

- `ContextVar`는 코드만 읽으면 어디서 값이 오는지 안 보인다. `tool_permissions.py` 설명과 테스트(동기 엔드포인트에서 요청자가 보이는지, 요청 뒤 `SYSTEM`으로 돌아오는지)로 보완했다.
- HTTP 밖 기본값이 `SYSTEM`이라, 새 HTTP 진입점이 미들웨어를 거치지 않으면 관리자로 돈다. 모든 HTTP 요청은 미들웨어를 거치므로 지금은 해당 없음.
- 정규식 의도 중 일정·할 일 추가 같은 일반 의도는 아직 범위를 따로 보지 않는다. 지금 `assistant:use`를 받는 기기는 아이폰 묶음(사용자 범위 전부)뿐이라 차이가 없다. 범위를 쪼갠 기기가 생기면 핸들러별 범위 표로 넓힌다.
- 다른 사용자가 집을 저장하지 않았으면 날씨는 기상청 기본 격자(환경 변수)로 나온다. 동 단위가 아닌 5km 격자라 남겨 두었다.

## 예상 면접 질문

- Q. confused deputy 문제란 무엇이고, AI 비서에서는 어떤 모습으로 나타나나? 어떻게 막았나?
- Q. 요청자 정보를 함수 인자 대신 `ContextVar`로 넘긴 이유는? 스레드 풀에서 실행되는 코드에서도 값이 유지되는 이유는?
- Q. 파일에 있던 운영 데이터를 DB로 옮길 때, 여러 번 실행해도 안전하게(idempotent) 만들려면 무엇을 지켜야 하나?
