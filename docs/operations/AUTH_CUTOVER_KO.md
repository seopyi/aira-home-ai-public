# 기기 토큰 강제 모드(enforce) 전환 절차

맥미니 ARIA 서버를 `ARIA_AUTH_MODE=log`(기록만)에서 `enforce`(막음)로 바꾸는 순서다.
**모든 기기를 등록하고 로그가 깨끗한 것을 본 뒤에만** 바꾼다. 하나라도 빠지면 그 기기는 바로 끊긴다.

설계: [decision_log/2026-12-07-auth-enforce-mode.md](../decision_log/2026-12-07-auth-enforce-mode.md)

## 0. 준비

- 서버가 이 저장소의 최신 `codex/repository-cleanup`(4단계 포함)으로 떠 있어야 한다.
- 아래 명령은 **맥미니에서** 실행한다. 초대 발급(`/server/admin/...`)은 이 Mac에서 직접 온 요청만 받는다.
- 서버 주소는 `http://127.0.0.1:8000`으로 적었다. 포트가 다르면 바꾼다.
- 서버가 Docker 안에서 돌면 맥미니 터미널 요청도 컨테이너 입장에서는 "바깥"이다. 그때는 컨테이너 안에서 보낸다:
  `docker compose exec aria-server curl ...` (컨테이너에 curl이 없으면 `python -c` 로 같은 요청을 보낸다).

## 1. 초대 코드 발급

`user_id`는 **그 기기가 지금 쓰고 있는 사용자 ID**와 같게 준다 (아이폰은 설정 화면의 사용자 ID, 보통 `default`). 다르면 enforce 뒤에 보이는 데이터가 바뀐다.

```bash
curl -s -X POST http://127.0.0.1:8000/server/admin/auth/invites -H 'Content-Type: application/json' -d '{"user_id":"default","preset":"iphone","ttl_minutes":30}'
```

```bash
curl -s -X POST http://127.0.0.1:8000/server/admin/auth/invites -H 'Content-Type: application/json' -d '{"user_id":"default","preset":"pc","ttl_minutes":30}'
```

- 응답의 `code`(`XXXX-XXXX-XXXX-XXXX`)는 한 번만 쓸 수 있고 30분 뒤 만료된다. 어디에도 저장하지 않는다.
- 범위: `iphone` = 관리자(`admin`)를 뺀 사용자 범위 전부, `pc` = 일정·할 일 읽기/쓰기, 목표 읽기·체크, 알람 읽기, 메모·구독.

## 2. 아이폰 등록

1. 앱 설정 → "기기 인증" → 초대 코드와 기기 이름 입력 → 등록.
2. 등록 후 기기 이름·사용자가 보이면 끝.

## 3. 바탕화면 PC 등록

PC 클라이언트(still-focus-desktop)에 기기 토큰 지원(3단계)이 들어간 뒤에 한다.
`POST /api/auth/register` `{"invite_code": "...", "device_name": "바탕화면 PC"}` → 받은 `token`을 PC가 저장하고 모든 요청에 `Authorization: Bearer <토큰>`을 붙인다.

## 4. 등록 확인

```bash
curl -s http://127.0.0.1:8000/server/admin/auth/devices
```

아이폰·PC가 `revoked_at` 없이 보이면 된다. 기기 ID만 보이고 토큰 값은 서버에 없다.

## 4-1. 주인 아이폰을 관리자로 올리기

대화로 스마트플러그·음악·볼륨·백업·서버 진단을 쓰려면 관리자 기기여야 한다. 초대 코드로는 관리자를 만들 수 없으므로, 등록한 뒤 **이 Mac에서** 역할을 올린다. 4번 목록에서 아이폰의 `id`를 확인한다.

```bash
curl -s -X PUT http://127.0.0.1:8000/server/admin/auth/devices/<아이폰 기기 ID>/role -H 'Content-Type: application/json' -d '{"role":"admin"}'
```

되돌릴 때는 `{"role":"user"}`. PC나 친구 기기는 올리지 않는다.

## 5. 로그가 깨끗한지 확인 (최소 하루)

기록 모드는 문제를 `auth[log] <종류> ...` 한 줄로 남긴다. 등록한 뒤 **하루 이상** 평소처럼 쓰고 본다.

```bash
docker compose logs --since 24h aria-server | grep 'auth\[log\]' | awk '{for(i=1;i<=NF;i++) if($i ~ /^auth\[log\]$/) print $(i+1)}' | sort | uniq -c
```

(Docker가 아니면 서버 로그 파일에 같은 `grep`을 쓴다.)

| 종류 | 0건이어야 하나 | 0건이 아니면 |
|---|---|---|
| `missing_token` | **예** | 토큰 없이 오는 기기가 있다. 줄에 찍힌 경로로 어느 기기인지 찾아 등록한다. 맥미니 자신의 요청이면 Docker 때문일 수 있다 (0번 참고). |
| `invalid_token` | **예** | 폐기·만료된 토큰을 쓰는 기기. 다시 등록한다. |
| `user_mismatch` | **예** | 기기가 보내는 `user_id`와 토큰 사용자가 다르다. enforce에서는 토큰 사용자로 바뀌므로 초대를 다시 발급한다. |
| `scope_denied` | 되도록 | 그 기기가 범위 밖 기능을 쓰고 있다. enforce에서는 403이 된다. 필요하면 범위를 넓혀 다시 발급한다. (예: PC의 목표 수정 `PATCH /api/goals/{id}`는 `goals:write`라 PC 범위 밖) |
| `unmapped_route` | 예 | 범위 표에 없는 경로. 서버 코드(`apps/server/auth_scopes.py`)를 고쳐야 한다. |
| `tool_admin_denied` | **예** | 관리자가 아닌 기기가 대화로 집 기기·서버 명령을 썼다. 주인 기기면 4-1로 올리고, 아니면 enforce 뒤 거절된다. |
| `tool_scope_denied` | 되도록 | 대화 속 도구가 그 기기 범위 밖이다 (예: PC 토큰으로 알람 만들기). |

## 6. enforce로 전환

서버 환경 설정(`.env` 등)에 넣고 서버를 다시 띄운다.

```
ARIA_AUTH_MODE=enforce
```

전환 직후 확인:

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/tasks
```

- 맥미니에서 직접 보낸 요청이라 200이어야 한다.
- 아이폰 앱에서 오늘 화면이 열리는지, PC에서 할 일이 보이는지 본다.
- 바깥(아이폰 LTE 등)에서 토큰 없이 보내면 401과 `X-ARIA-Auth-Error: device_token_missing` 헤더가 와야 한다.
- 막힌 요청은 `auth[enforce] denied <코드> <메서드> <경로> device=<기기 ID>`로 남는다.

## 7. 문제가 생기면 되돌리기

`ARIA_AUTH_MODE=log`로 바꾸고 서버를 다시 띄운다. 데이터는 바뀌지 않는다 (enforce는 요청을 막거나 `user_id`를 고정할 뿐 저장된 데이터를 옮기지 않는다).

- 기기 하나만 문제면: `curl -s -X DELETE http://127.0.0.1:8000/server/admin/auth/devices/<기기 ID>`로 폐기하고 1번부터 다시 등록한다.
- 토큰이 새어 나간 것 같으면: 그 기기를 폐기하고, Cloudflare에서 해당 서비스 토큰도 끊는다.

## 401·403 읽는 법

| 응답 | 뜻 |
|---|---|
| 401 + `X-ARIA-Auth-Error: device_token_*` | ARIA 기기 토큰 문제 (없음·모름·폐기·만료). 다시 등록 |
| 403 + `X-ARIA-Auth-Error: scope_denied` / `admin_required` | 기기 토큰은 맞지만 그 기능 권한이 없음 |
| 403·302 (헤더 없음, Cloudflare 페이지) | 외부 연결 키(Cloudflare Access) 문제. 앱 설정의 연결 키 확인 |
