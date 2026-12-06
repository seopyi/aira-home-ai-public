# 두 세션이 같은 버그를 따로 고쳐 PR이 충돌

## 상황
- 브랜치: `feat/auth-enforce` (PR #12, 기준 `codex/repository-cleanup`)
- PR #12 CI에서 인증과 무관한 주간 리포트 테스트가 실패했다. 원인(리포트가 `datetime.now()`로 주를 계산해 UTC 러너에서 한 주 어긋남)을 찾아 `fix:` 커밋으로 고치고 push했다.
- 그 사이 다른 세션이 **같은 버그**를 PR #11로 고쳐 기준 브랜치에 병합했다.
- GitHub에서 PR #12가 `CONFLICTING`이 됐다. 로컬에서 기준 브랜치를 병합하자:
  ```
  git fetch origin
  git merge origin/codex/repository-cleanup
  충돌 (내용): aria_core/reports/weekly.py에 병합 충돌
  ```

## 원인
- 두 브랜치가 `weekly.py`의 같은 두 줄을 바꿨다. 코드는 똑같이 `now = now_local()`이었지만 **주석 문구가 달라서** Git은 같은 변경으로 보지 못하고 충돌로 표시했다.
- Git의 3-way 병합은 줄 내용이 한 글자라도 다르면 자동으로 고르지 않는다.
- CI는 PR 브랜치와 기준 브랜치를 합친 결과로 돈다. 충돌이 나면 체크 자체가 돌지 않는다(체크 0개, `mergeStateStatus: DIRTY`).

## 해결
```
git switch -c wip/auth-admin && git add -A && git commit -m "wip: ..."   # 진행 중인 다음 단계 작업을 임시 커밋으로 비킴
git switch feat/auth-enforce
git merge origin/codex/repository-cleanup
git checkout --theirs aria_core/reports/weekly.py    # 이미 병합된 쪽(기준 브랜치)을 그대로 쓴다
git add aria_core/reports/weekly.py
git rm docs/fix/weekly-report-server-timezone.md      # 같은 내용의 문서가 기준 브랜치에 이미 있음
git commit
```
- 고려한 다른 방법
  - `git rebase` 후 내 `fix` 커밋을 빼기: 이미 push한 브랜치라 force push가 필요해 피했다.
  - `git revert`로 내 커밋을 되돌린 뒤 병합: 기록이 더 길어지고 결과는 같다.
- 진행 중이던 5단계 작업은 `git stash` 대신 임시 커밋으로 보관했다. stash 목록은 다른 작업 폴더(worktree)와 공유돼 다른 세션이 꺼낼 위험이 있다.

## 배운 점 / 예방법
- CI에서 "내 변경과 무관한" 실패를 보면, 고치기 전에 기준 브랜치에 이미 고친 커밋이 있는지 `git fetch && git log HEAD..origin/<기준>`으로 먼저 본다.
- 여러 세션이 같은 기준 브랜치로 PR을 낼 때는 공유 노트에 "지금 고치는 버그"를 남긴다.

## 예상 면접 질문
- Q. 두 브랜치가 같은 수정을 했는데 왜 Git은 충돌을 냈나?
- Q. 이미 push한 브랜치에서 충돌을 풀 때 rebase 대신 merge를 고른 이유는?
- Q. `git checkout --ours`와 `--theirs`는 merge와 rebase에서 각각 무엇을 가리키나?
