# Decision Log

프로젝트의 중요한 기술·제품 의사결정과 그 근거를 기록하는 폴더입니다.

## 작성 기준

- 되돌리기 어렵거나 여러 영역에 영향을 주는 결정을 기록합니다.
- 파일명은 `YYYY-MM-DD-short-title.md` 형식을 사용합니다.
- 결정이 바뀌어도 기존 기록은 삭제하지 않고, 새 기록에서 대체된 문서를 연결합니다.
- 상태는 `proposed`, `accepted`, `superseded`, `deprecated` 중 하나로 표시합니다.
- 작성 방법은 [`engineering-decision-log` 스킬](../../.claude/skills/engineering-decision-log/SKILL.md)을 따릅니다. "왜 했나"는 여기에, "그 기술이 뭔가"는 `docs/study/`에 남깁니다.

## 색인

최신이 위. 새 기록을 쓰면 여기 한 줄을 더한다.

- [2026-12-07: 구글·카카오 로그인으로 기기 토큰 발급](2026-12-07-social-login.md) — ID 토큰(OIDC)을 서버가 JWKS로 검증, 신원은 공급자+`sub`. 주인은 설정, 그 밖은 초대 코드. nonce는 서버 발급 1회용.
- [2026-12-07: 메모를 일정·할 일·대화와 연결](2026-12-07-memo-to-schedule-link.md) — 버튼으로 해석하고 확인한 줄만 등록, 줄↔일정 연결은 따로 저장해 중복 방지·[다시 반영]. 자유 메모는 숨은 할 일 대신 받은 메모로.
- [2026-12-07: 대화 도구 권한과 사용자별 장소 기억](2026-12-07-tool-permissions-and-per-user-places.md) — 대화 도구는 보낸 기기의 권한으로 실행하고, 집 위치·장소 기억은 사용자별 DB로 옮긴다.
- [2026-12-07: 기기 토큰 강제 모드](2026-12-07-auth-enforce-mode.md) — log→enforce 단계적 전환. 기본값은 log, enforce에서 사용자를 토큰으로 고정한다.
- [2026-12-06: 아이폰 기기 토큰 키체인 저장](2026-12-06-ios-device-token-keychain.md) — 서버 origin별로 `AfterFirstUnlockThisDeviceOnly` 키체인에 둔다.
- [2026-12-05: 토큰 해시 저장과 일회용 초대 코드](2026-12-05-device-token-storage-and-invites.md) — 토큰 원문은 저장하지 않고, 기기 등록은 사용자 고정·관리자 불가 초대 코드로.
- [2026-12-05: 앱 API 인증을 기기별 토큰 + 범위(C안)로](2026-12-05-device-scoped-auth.md) — 임시 방편(A·B안) 없이 바로 C안. 완성 전 위험은 감수 조건과 함께 기록.
- [2026-08-06: 서버의 PC 경로 주입 제거](2026-08-06-remove-server-pc-path-bootstrap.md) — 서버가 PC 클라이언트 경로를 전역으로 끌어오지 않게 한다.
- [2026-08-05: 데스크톱의 계획·컨디션 정책을 공용으로](2026-08-05-shared-planning-and-insights.md) — 계획·인사이트 규칙을 PC 클라이언트에서 꺼낸다.
- [2026-08-05: 공용 런타임 연동 분리](2026-08-05-shared-runtime-integrations.md) — 런타임 연동을 PC 클라이언트 밖으로 옮긴다.
- [2026-08-05: 서버가 공용 API 라우터를 소유](2026-08-05-server-owned-api-router.md) — 앱 API 라우터의 주인을 서버로.
- [2026-08-05: 리팩토링 전 파이썬 계약 테스트 기준선](2026-08-05-python-test-baseline.md) — 구조를 바꾸기 전에 테스트 기준선을 먼저 만든다.
- [2026-08-05: 루트 `aria_core` 공용 패키지 시작](2026-08-05-canonical-core-package.md) — 서버·PC가 같이 쓰는 코드를 `aria_core`에 모은다.

## 권장 문서 형식

```markdown
# 제목

- 날짜: YYYY-MM-DD
- 상태: proposed | accepted | superseded | deprecated
- 관련 코드/커밋:

## Problem

## Evidence

## Goal

## Requirements

## Alternatives

## Decision

## Trade-offs

## User Contribution

## AI Assistance

## Implementation

## Verification

## Result

## Failed Attempts and Changes

## Remaining Risks

## Retrospective
```
