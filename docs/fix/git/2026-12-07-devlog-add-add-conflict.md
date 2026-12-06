# 같은 날짜 작업 일지를 두 브랜치가 각자 만들어 생긴 add/add 충돌

## 상황

- 브랜치: `fix/korean-week-and-stt` → PR 대상 `codex/repository-cleanup`
- 미리 확인한 명령: `git merge-tree --write-tree --name-only codex/repository-cleanup fix/korean-week-and-stt`
- 충돌 파일: `docs/devlog/2026-12-05.md`

버그 수정 브랜치를 만든 뒤, 다른 세션이 같은 날 `feat/device-token-auth`에서 같은 경로의 일지를 새로 만들었고 그 PR(#6)이 먼저 병합됐다.

## 원인

두 브랜치의 공통 조상에는 이 파일이 없었다. 양쪽이 같은 경로에 서로 다른 내용으로 파일을 **새로 추가**해서 Git이 어느 쪽을 쓸지 정할 수 없었다(add/add 충돌). 한쪽만 고친 경우와 달리 줄 단위로 합칠 기준(공통 조상의 내용)이 없다.

## 해결

```bash
git switch fix/korean-week-and-stt
git merge codex/repository-cleanup        # 충돌 발생
# 두 버전을 섹션으로 나눠 한 파일로 합침
git show codex/repository-cleanup:docs/devlog/2026-12-05.md   # 상대 내용 확인
git add docs/devlog/2026-12-05.md
git commit --no-edit
python -m unittest discover -s tests       # 803개 통과 확인 후 push
```

고려한 다른 방법: `git rebase codex/repository-cleanup`도 같은 충돌이 나고, 이미 push한 브랜치의 이력을 바꾸게 된다. PR 브랜치에 대상 브랜치를 병합하는 쪽이 이력을 보존해서 이 방법을 골랐다.

## 배운 점 / 예방법

- 여러 세션·브랜치가 동시에 일하면 "날짜별 파일"처럼 이름이 정해진 파일은 충돌하기 쉽다. 일지는 오늘 파일이 있으면 덧붙이는 규칙이지만, 브랜치가 갈라진 뒤에는 서로의 파일이 보이지 않는다.
- PR을 열기 전에 `git merge-tree`로 충돌 여부를 먼저 보면 작업 폴더를 건드리지 않고 확인할 수 있다.

## 예상 면접 질문

- Q. add/add 충돌은 일반적인 내용 충돌과 무엇이 다른가?
- Q. PR 브랜치를 최신으로 맞출 때 merge와 rebase 중 무엇을 쓰나? 이미 push한 브랜치라면?
- Q. 작업 폴더를 바꾸지 않고 두 브랜치의 병합 충돌을 미리 확인하는 방법은?
