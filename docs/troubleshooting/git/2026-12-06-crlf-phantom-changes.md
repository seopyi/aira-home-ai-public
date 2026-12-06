# 손대지 않은 파일이 "수정됨"으로 떠서 브랜치 전환이 막힘 (CRLF ↔ .gitattributes)

## 상황

- worktree 브랜치 `claude/admiring-vaughan-407004`(커밋 `da58958`, `main` 계열)에서 아이폰 작업용 브랜치를 `feat/device-token-auth` 위에 새로 만들려고 했다.
- 아무것도 고치지 않았는데 `git status`에 26개 파일이 ` M`으로 떴다 (`apps/pc-assistant/*.py`, `run-server.sh`, `docs/TROUBLESHOOTING.md` 등).
- `git checkout -- .`로 되돌려도 그대로 ` M`.
- `git switch -c feat/ios-device-token feat/device-token-auth` →
  `브랜치를 전환하기 전에 변경 사항을 커밋하거나 스태시하십시오. 중지함`
- `git diff`를 보면 `warning: in the working copy of '...', CRLF will be replaced by LF the next time Git touches it`.

## 원인

- `.gitattributes`에 `*.py text eol=lf`, `*.md text eol=lf` 같은 규칙이 있다. "저장소 안(index)에는 LF로 넣는다"는 뜻이다.
- 그런데 `da58958`에 들어 있는 해당 파일 blob은 **CRLF로 커밋돼 있었다**.
  - 확인: `git show da58958:run-server.sh | file -` → `with CRLF, LF line terminators`
- Git은 작업 폴더 파일을 index와 비교할 때 `.gitattributes` 규칙으로 정규화(CRLF→LF)한 결과를 본다. 정규화 결과(LF)가 커밋된 blob(CRLF)과 다르니 "수정됨"이다. `checkout -- .`로 다시 꺼내도 같은 CRLF blob이 나오므로 영원히 수정됨 상태가 반복된다.
- 전환 대상 브랜치(`feat/device-token-auth`)에서는 이 파일들이 LF로 정리돼 있어 내용이 달랐고, Git은 "덮어쓰면 로컬 수정이 사라진다"고 보고 전환을 거부했다.

## 해결

1. 정말 줄바꿈 차이뿐인지 먼저 확인 (내용 손실이 없는지):
   ```bash
   git diff --ignore-cr-at-eol | wc -l   # 0 → 줄바꿈 말고는 차이 없음
   ```
2. 차이가 줄바꿈뿐이라 버려도 잃는 것이 없으므로, 로컬 변경을 버리고 전환:
   ```bash
   git switch --discard-changes -c feat/ios-device-token feat/device-token-auth
   ```
3. 새 브랜치에서는 `git ls-files --eol`이 `i/lf w/lf attr/text eol=lf`로 정상.

고려했던 다른 방법
- `git stash`: stash 목록은 모든 worktree가 함께 쓰므로 다른 세션 것과 섞일 수 있고, 줄바꿈 잡음을 보관할 이유도 없다.
- `git add --renormalize .` 후 커밋: 근본 해결이지만 `main` 계열에 줄바꿈 정리 커밋을 따로 넣는 일이라 이번 작업 범위 밖. `codex/repository-cleanup`에서는 이미 정리돼 있다.

## 배운 점 / 예방법

- "아무것도 안 했는데 수정됨"이면 `git diff --ignore-cr-at-eol` 또는 `git diff -w`로 내용 차이인지 먼저 본다.
- `.gitattributes`에 `eol` 규칙을 추가하면 **같은 커밋에서** `git add --renormalize .`로 기존 파일을 정규화해야 한다. 안 그러면 규칙과 다른 blob이 남아 모든 clone·worktree에서 유령 변경이 생긴다.
- 날려도 되는지 확인한 뒤에만 `--discard-changes`(또는 `-f`)를 쓴다.

## 예상 면접 질문

- Q. `.gitattributes`의 `text eol=lf`는 무엇을 하며, 규칙을 추가한 뒤 기존 파일에 `--renormalize`가 필요한 이유는?
- Q. 아무것도 수정하지 않았는데 `git status`에 파일이 수정됨으로 나올 때 원인을 어떻게 좁혀 가나요?
- Q. 여러 worktree를 쓸 때 `git stash`를 조심해야 하는 이유는?
