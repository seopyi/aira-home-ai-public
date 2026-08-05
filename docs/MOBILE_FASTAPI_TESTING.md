# Mobile FastAPI Testing

이 문서는 모바일 앱이 FastAPI 서버와 바로 연결되는지 빠르게 점검하기 위한 개발용 가이드입니다.

## 준비된 상태

- Android 앱 기본 서버 주소는 빌드 시점의 `ARIA_SERVER_URL` 값으로 주입됩니다.
- 앱의 `설정` 화면에서 서버 주소를 테스트하고 저장할 수 있습니다.
- `run-server-mobile-dev.sh` / `run-server-mobile-dev.bat`로 모바일 기기에서 접근 가능한 `0.0.0.0:8000` 서버를 바로 실행할 수 있습니다.
- Android 쪽에서는 HTTP cleartext를 허용해 로컬 IP나 Mac mini IP로 바로 테스트할 수 있습니다.

## 1. FastAPI 서버 실행

Windows:

```bat
run-server-mobile-dev.bat
```

macOS / Linux:

```bash
./run-server-mobile-dev.sh
```

기본 포트는 `8000`이고, 같은 네트워크의 기기에서 접속할 수 있도록 `0.0.0.0`으로 바인딩합니다.

## 2. 서버 확인

같은 장비에서 먼저 아래 엔드포인트가 열리는지 확인합니다.

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/api/today
curl http://127.0.0.1:8000/server/briefing/today
```

## 3. 모바일에서 어떤 주소를 써야 하는지

- Android 에뮬레이터에서 같은 PC의 서버를 붙일 때: `http://10.0.2.2:8000/`
- 실제 안드로이드 기기에서 같은 Wi-Fi의 개발 PC 또는 Mac mini를 붙일 때: `http://<LAN_IP>:8000/`
- Mac mini에서 서버를 띄우고 모바일로 붙일 때: `http://<MAC_MINI_IP>:8000/`

예시:

```text
http://192.168.0.15:8000/
```

## 4. Android 빌드 시 기본 서버 주소 바꾸기

기본값은 `http://10.0.2.2:8000/` 입니다.

실기기 테스트용으로 기본 주소를 바꿔 설치하려면:

```bash
cd apps/mobile/android
./gradlew installDebug -PARIA_SERVER_URL=http://192.168.0.15:8000/
```

Windows PowerShell:

```powershell
Set-Location apps/mobile/android
.\gradlew.bat installDebug -PARIA_SERVER_URL=http://192.168.0.15:8000/
```

`ARIA_SERVER_URL`은 Gradle property나 환경 변수로도 넣을 수 있습니다.

## 5. 앱 안에서 서버 주소 바꾸기

- 하단 탭의 `설정`으로 이동
- `FastAPI URL` 입력
- `연결 테스트`로 `/health` 확인
- `저장하고 새로고침`으로 저장

## 6. 추천 테스트 순서

1. 서버 실행
2. 브라우저나 `curl`로 `/health` 확인
3. 앱에서 `설정` 화면으로 들어가 서버 URL 테스트
4. 홈, 오늘, 인사이트 화면이 실제 데이터로 채워지는지 확인
5. 대화 화면에서 `/server/assistant/respond` 응답이 오는지 확인

## 7. 흔한 문제

- 앱은 열리는데 데이터가 안 뜨는 경우: 서버 URL이 `127.0.0.1`로 되어 있는지 확인
- 실기기에서 연결이 안 되는 경우: 모바일과 서버가 같은 Wi-Fi인지 확인
- Docker 또는 방화벽을 쓰는 경우: `8000` 포트 인바운드 허용 여부 확인
- SQLite 대신 Postgres를 쓰더라도 모바일은 FastAPI만 바라보면 됩니다
