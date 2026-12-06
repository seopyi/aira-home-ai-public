# 같은 작업 일지 끝에 두 브랜치가 각자 덧붙여 생긴 내용 충돌

## 상황

- 브랜치: `feat/memo-to-schedule` → PR 대상 `codex/repository-cleanup`
- 명령: `git fetch origin && git merge origin/codex/repository-cleanup`
- 충돌 파일: `docs/devlog/2026-12-07.md` (`충돌 (내용)`)

이 브랜치를 만든 뒤 다른 세션의 PR #16(문서 정리)·#19(지오펜싱)이 먼저 병합됐다. 세 브랜치 모두 오늘 일지 **맨 끝에** 자기 절을 덧붙였다.

## 원인

[어제 기록](2026-12-07-devlog-add-add-conflict.md)과 달리 파일은 공통 조상에 이미 있었다(add/add 아님). 문제는 **위치**다. 양쪽이 공통 조상의 같은 마지막 줄 뒤에 서로 다른 줄을 넣었다. Git은 "같은 자리에 다른 내용"으로 보고, 어느 쪽을 먼저 둘지 정하지 않는다. 내용이 겹치지 않아도 같은 자리면 충돌한다.

## 해결

```bash
git merge origin/codex/repository-cleanup   # docs/devlog/2026-12-07.md 충돌
# <<<<<<< HEAD (내 절) / ======= / >>>>>>> (대상 브랜치의 두 절)
# 둘 다 살리고 순서는 병합된 시간 순: 대상 브랜치 절들 → 내 절
git add docs/devlog/2026-12-07.md docs/decision_log/README.md
git commit --no-edit
python -m unittest discover -s tests          # 병합 뒤 전체 테스트 다시 확인
```

색인(`docs/decision_log/README.md`)은 다른 세션이 만든 것을 그대로 받고, 내 기록 한 줄을 맨 위(최신이 위 규칙)에 더했다.

고려한 다른 방법: `git checkout --theirs`/`--ours`로 한쪽만 고르면 다른 세션의 일지가 사라진다. 작업 일지는 둘 다 사실이라 합치는 것만 맞다.

## 배운 점 / 예방법

- "파일 끝에 덧붙이기"는 여러 브랜치가 동시에 하면 거의 항상 충돌한다. 덧붙이는 자리가 모두 같기 때문이다.
- 그래서 PR 직전에 기준 브랜치를 한 번 더 받아 병합하고, 충돌이 나면 두 쪽을 모두 살린다. 일지·색인 같은 "모두가 덧붙이는 파일"은 충돌을 실패가 아니라 정상 절차로 본다.

## 예상 면접 질문

- Q. 두 브랜치가 겹치지 않는 내용을 같은 파일 끝에 덧붙였는데도 충돌이 나는 이유는?
- Q. 충돌 해결에서 `--ours`/`--theirs`를 쓰면 안 되는 경우는?
