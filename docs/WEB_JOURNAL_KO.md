# 웹 하루 기록

2026-11-09 추가. [아리아 웹](https://aria.hoseop.dev/web#journal)에서 기존 FastAPI와 중앙 DB를 사용한다.

## 사용

- 기본 메뉴는 **하루 기록**, 기존 일정·할 일·알람은 **일정 · 할 일**에 있다.
- 한국 날짜 기준 오늘·어제·이전/다음·날짜 선택을 지원한다. 선택 날짜는 URL의 `date`에 남아 새로고침해도 유지된다.
- 입력을 1초 멈추면 자동 저장한다. 저장 버튼과 Ctrl/Cmd+S도 사용할 수 있다.
- 저장 상태는 브라우저 임시 저장과 서버 저장을 구분한다. 서버에 저장돼야 다른 기기에서도 볼 수 있다.
- 실패한 초안은 사용자·날짜별 localStorage에 보관한다. 같은 브라우저에서 다시 열면 복구하고 연결 복구·수동 저장 시 재시도한다. 임시 보관도 불가능하면 안내하고 저장되지 않은 글의 날짜·사용자 전환을 막는다. 브라우저 데이터를 지우면 임시 글은 사라진다.
- **글 내려받기**는 날짜와 본문을 UTF-8 텍스트로 내려받는다.
- **하루의 발자취**는 취침·기상, 운동·식사·물, 완료한 날짜별 할 일, 꾸준히 실천/쉼을 조회한다. 예정된 일정과 체크 전 할 일을 완료로 표시하지 않는다.
- **지난 기록**은 비어 있지 않은 회고를 날짜순으로 30개씩 조회한다.
- 다른 창/기기와의 충돌 시 서버 글을 확인하고 현재 글 저장 또는 서버 글 이어쓰기를 선택한다.
- 일기 본문은 명령 해석기나 외부 AI에 보내지 않는다. iOS에는 이 편집 화면을 추가하지 않았다.

## 구현

- `apps/server/web/`: HTML·CSS·모듈 JS. 정적 자산도 기존 private/no-store 미들웨어를 따른다.
- `apps/server/reflections_api.py`: `GET /api/reflections`, `GET /api/reflections/history`, `GET/PUT /api/reflections/{date}`, `GET /api/reflections/{date}/context`.
- `aria_core/db/reflections.py`: 기존 `journal_entries`에 사용자·날짜로 만든 안정적인 ID와 `daily-reflection` 태그를 쓴다. 기존 일기와 `condition` 행은 수정하지 않는다.
- 추가 열 `revision`·`updated_at`은 SQLite/PostgreSQL 초기화에서 기존 행을 보존하며 추가한다.
- revision과 조건부 UPDATE/INSERT로 경쟁 저장을 검사한다. 같은 본문 재전송은 중복 행이나 새 revision을 만들지 않는다. SQLite는 기존 atomic 트랜잭션도 사용한다.
- 한 편은 최대 100,000자다. 날짜·revision·이력 조회 범위를 검증한다.
- 기존 Cloudflare Access 정책·Tunnel·서비스 토큰 범위는 유지한다.

## 로그인 오류 복구

Cloudflare 콜백에서 `invalid state`가 보이면 콜백 주소를 새로고침하거나 북마크하지 않는다.
원래 [웹 주소](https://aria.hoseop.dev/web)에서 로그인 절차를 다시 시작하고 같은 브라우저에서 끝낸다.
2026-11-09 인앱 브라우저에서 이 방법으로 기존 로그인을 마치고 실제 웹 화면에 진입했다.
회고 코드가 Cloudflare의 콜백을 직접 수정하는 구조는 아니다.

## 검증

```sh
.venv/bin/python -m unittest tests.test_reflections tests.test_external_access_security tests.test_mobile_security tests.test_insight_summary tests.test_sleep_condition -q
node --input-type=module --check < apps/server/web/app.js
node --input-type=module --check < apps/server/web/journal.js
```

서버 검사 39개(회고 신규 8개)를 통과했다. 생성·수정·재전송·사용자/날짜 격리·동시 생성/수정·충돌·이력 페이지·컨디션 보존·마이그레이션 반복·한국 날짜·생활 기록 구분을 확인한다.
브라우저는 `tests/fixtures/journal_ui_server.py`의 폐기용 DB에서 자동 저장 후 새로고침, 저장 실패 후 초안/날짜 이동 복구, 충돌 후 추가 입력/새로고침/명시적 저장, 느린 응답 중 추가 입력, 사용자 전환, 일정 메뉴, 390px에서 가로 넘침 없음을 확인했다.
운영 DB에는 검증용 일기를 쓰지 않는다.
