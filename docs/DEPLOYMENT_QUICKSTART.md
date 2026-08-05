# Deployment Quickstart

이 프로젝트는 보통 아래 구조로 배포합니다.

- 서버: 내가 배포해서 계속 켜둠
- 안드로이드 앱: 사용자가 다운로드해서 설치
- PC 음성 비서: 필요하면 별도 배포

즉, 사용자가 서버까지 직접 받는 구조가 아니라, 서버는 운영자가 띄우고 앱만 내려받아 쓰는 구조입니다.

## 가장 현실적인 현재 배포 방식

현재 repo 기준으로 가장 쉬운 방식은 이것입니다.

1. 서버를 Docker로 배포한다
2. 안드로이드 앱을 APK로 빌드한다
3. APK 파일을 사용자에게 전달한다
4. 앱 안에서 서버 주소를 내 서버로 맞춘다

## 1. 서버 배포

루트에서 실행:

```powershell
docker compose up -d --build
```

또는 Windows 스크립트:

```powershell
.\run-docker-server.bat
```

Postgres 포함해서 올리려면:

```powershell
.\run-docker-server-postgres.bat
```

서버 확인:

```powershell
curl http://127.0.0.1:8000/health
```

외부 기기에서 쓸 거면:

- 집 안에서만 쓸 경우: Mac mini나 PC의 LAN IP 사용
- 외부에서도 쓸 경우: 포트포워딩, DDNS, HTTPS, 보안 설정 추가 필요

## 2. 안드로이드 앱 빌드

테스트용 APK:

```powershell
Set-Location apps/mobile/android
.\gradlew.bat assembleDebug
```

서버 주소를 빌드 시 박아 넣으려면:

```powershell
Set-Location apps/mobile/android
.\gradlew.bat assembleDebug -PARIA_SERVER_URL=http://192.168.0.15:8000/
```

생성 위치:

- `apps/mobile/android/app/build/outputs/apk/debug/app-debug.apk`

## 3. 사용자에게 다운로드하게 하는 방법

현재 바로 가능한 방법:

- APK 파일을 직접 전달
- Google Drive, Dropbox, 사내 파일 서버 등에 업로드
- 사용자가 APK를 다운로드해서 설치

주의:

- 이 방식은 보통 `알 수 없는 앱 설치 허용`이 필요함
- 내부 테스트나 소규모 배포엔 좋지만, 일반 공개 배포엔 Play Store가 더 적합함

## 4. Play Store 배포를 하려면

지금 repo에는 릴리즈 서명 설정이 아직 보이지 않습니다.
그래서 스토어 배포 전에는 아래가 더 필요합니다.

- keystore 생성
- Android release signing 설정
- `bundleRelease` 빌드
- Google Play Console 등록
- 앱 아이콘, 설명, 스크린샷, 개인정보 처리방침 준비

즉, 지금은 "디버그 APK 배포"는 가능하고,
"정식 스토어 배포"는 추가 설정이 필요한 상태입니다.

## 5. 앱이 실제로 동작하려면

모바일 앱은 단독으로 완성되는 구조가 아니라 서버와 붙어야 합니다.

즉:

- 서버가 살아 있어야 함
- 앱의 서버 주소가 맞아야 함
- 모바일이 그 서버에 접근 가능해야 함

앱 안에서 서버 주소를 바꾸는 방법:

- `설정` 화면 진입
- `FastAPI URL` 입력
- `연결 테스트`
- `저장하고 새로고침`

## 6. PC 음성 비서는?

PC 음성 비서는 일반 사용자 다운로드용 패키지로 아직 정리된 상태는 아닙니다.
현재는 소스 실행 형태에 가깝습니다.

실행:

```powershell
.\run-pc-assistant.bat
```

웹 대시보드:

```powershell
.\run-pc-web.bat
```

나중에 일반 사용자 배포를 하려면 보통:

- PyInstaller 같은 걸로 exe 패키징
- 설치기 제작
- 환경변수/모델/오디오 장치 설정 정리

가 추가로 필요합니다.

## 추천하는 실제 순서

처음 배포를 시험해보려면 아래 순서가 제일 쉽습니다.

1. Docker로 서버를 띄운다
2. `curl /health`로 서버가 사는지 확인한다
3. Android APK를 빌드한다
4. APK를 폰에 설치한다
5. 앱 설정에서 서버 URL을 맞춘다
6. 홈/오늘/인사이트 화면이 데이터와 연결되는지 확인한다

## 한 줄 요약

이 프로젝트는 "사용자가 서버까지 설치하는 앱"이 아니라,
"운영자가 서버를 배포하고 사용자는 앱(APK)을 다운받아 붙는 구조"로 이해하면 가장 맞습니다.
