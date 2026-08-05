# Decision Log

프로젝트의 중요한 기술·제품 의사결정과 그 근거를 기록하는 폴더입니다.

## 작성 기준

- 되돌리기 어렵거나 여러 영역에 영향을 주는 결정을 기록합니다.
- 파일명은 `YYYY-MM-DD-short-title.md` 형식을 사용합니다.
- 결정이 바뀌어도 기존 기록은 삭제하지 않고, 새 기록에서 대체된 문서를 연결합니다.
- 상태는 `proposed`, `accepted`, `superseded`, `deprecated` 중 하나로 표시합니다.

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
