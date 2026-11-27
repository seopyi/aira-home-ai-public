# ARIA iPhone 설치 안내

기준일: 2026-10-18. SwiftUI 네이티브 앱이며 iOS 17 이상이 필요하다. 서버 주소는 `https://aria.hoseop.dev/`다.

## 2026-11-06 최신 설치 상태

채팅의 기상·꾸준히·수면 컨디션 연결과 화면 즉시 갱신은 후속 **빌드 8 소스**다. 서버는 운영에 반영하고 기존 기록 보존을 대조했으며 관련 채팅→화면 UI와 Swift 단위 71개를 통과했다. 빌드 8은 macOS 키체인 서명 승인 대기이며 아직 설치 완료로 표시하지 않는다. 최신 상태는 `docs/evaluation/2026-11-06-connected-lifelog.json`을 따른다.

꾸준히 상세 스크롤 닫기 방지와 영양제 목록 추가·편집을 포함한 **ARIA 1.0(빌드 7)**을 iPhone 16 Pro에 덮어 설치했다. 서명 검증·실제 설치 버전 조회·앱 실행을 확인했고 중앙 서버의 목록 저장도 반영했다. 기존 목표 19개와 설명·실천 요약을 보존했으며 Python 81개·Swift 단위 70개·관련 UI 3개를 통과했다. 산출물은 `build/ios/ARIA-1.0-build7.app`이며 `docs/evaluation/2026-11-06-supplements-scroll.json`을 따른다. 아래 사이트 빌드 6은 직전 설치 상태다.

iPhone 16 Pro에 내 사이트 화면을 정리한 **ARIA 1.0(빌드 6)**을 다시 덮어 설치하고 앱 실행을 확인했다. 하단 수집 출처 목록은 접혀 있고 관심 소식은 처음 3개 제목만 표시하며 요약을 펼칠 수 있다. 관련 단위 2개·기존 사이트 UI 1개와 서명 검증을 통과했다. 산출물은 `build/ios/ARIA-1.0-build6-sites-20261106.app`, 검증 기록은 `docs/evaluation/2026-11-06-sites-detail.json`이다.

## 2026-11-05 설치 상태

iPhone 16 Pro에 **ARIA 1.0(빌드 6)**을 기존 앱 위에 설치하고 실제 설치 버전 조회와 앱 프로세스 실행을 확인했다. 날짜별 할 일·체크 시각·기상 브리핑, 간단한 생활 체크, 캘린더 알림 제외와 최근 대화 날짜별 표시가 포함된다. 서명 검증이 성공했으며 산출물은 `build/ios/ARIA-1.0-build6.app`이다. 무료 프로필 만료는 **2026-11-10 02:51:55 KST**다. 사용자 화면 확인·실제 음성 호출 성공과 구분한다. 이전의 빌드 6 미설치·서명 대기 기록은 후속 연결로 해결했다. `docs/evaluation/2026-11-05-daily-checklist.json`을 따른다.

USB `PowerConf` 입력·출력 스트림과 상시 음성 프로세스의 웨이크 준비를 확인했다. 현재 모드는 외출(`away`)이며, 집 음성을 쓰려면 앱에서 집으로 전환한다. 물리 연결만으로 집/외출 상태를 바꾸지 않는다.

## 2026-11-03 이전 설치 상태

iPhone 16 Pro에 **ARIA 1.0(빌드 5)**를 기존 앱 위에 설치했고, 개발자 신뢰 후 사용자가 실행을 확인했다. 이전 빌드 3/4 설치 보류 안내는 과거 기록이다. 건강 기록 조회 경쟁과 인사이트 복귀 갱신을 수정했고, 이전에 설치하지 못했던 폴더/계획/화면 개선도 최신 소스에 포함했다. Swift 62개와 인사이트 UI 3개를 검증했다. 서명된 앱은 `build/ios/ARIA-1.0-build5.app`이며 무료 프로필 만료는 **2026-11-10 02:51:55 KST**다. 키체인/개발자 신뢰는 사용자가 직접 승인했다. 서버/데이터 검증은 `docs/evaluation/2026-11-03-collected-data-review.json`과 `docs/COLLECTED_DATA_REVIEW_2026-11-03_KO.md`를 따른다.

## 2026-10-23 실사용 업데이트

- 최신 폴더 UI는 **빌드 4 소스**다. 최종 기간은 **10/24(토)~11/23(월)**이며 서버의 기존 17개 기간은 반영했다. 꾸준히 첫 화면에 `10월 24일 한 달 목표` 하나를 표시하고 안쪽에서 오늘 체크/전체 계획/수정/추가를 관리한다. 변경 후 Swift 60개/폴더 UI 2개를 통과했다. 사용자는 아직 iPhone 업데이트를 하지 않았다고 밝혀 설치는 진행하지 않았다. 마지막 기기 조회는 빌드 2다. 날짜 변경 전 빌드 4 서명은 완료됐지만 변경 후 재서명이 다시 Keychain 승인을 기다려 중단했고, 실제 설치 재개 시 최신 소스를 새로 서명한다. `docs/evaluation/2026-10-23-practice-folders.json`이 최신 상태다.

- iPhone 16 Pro(iOS 27.0.1)에 **ARIA 1.0(빌드 2)**를 기존 앱 위에 설치하고 실행했다. 기존 앱 데이터와 Keychain 연결 설정을 유지한다. 사용자가 실제 iPhone의 알림 테스트 수신을 확인했다.
- 운영 서버/집 클라이언트를 정상 재시작했고, 백업과 비교해 일정·할 일·알람·목표 ID를 보존했다. 인증된 외부 상태·모드·알림·사이트·리포트 조회가 200이다. 인증 없는 접근과 외부 관리 접근은 계속 차단한다.
- 기존 10월 25일 만료 프로필을 갱신했다. **현재 무료 서명은 2026-10-30 02:46 KST까지**다. 이후에도 사용하려면 만료 전에 Xcode에서 새 서명으로 덮어 설치한다. 앱을 삭제할 필요는 없다.
- 홈 **아리아 안내 모드**에서 집/외출을 선택하고, **알림 켜기 → 알림 테스트**로 확인한다. Firebase 없는 현재 빌드는 휴대폰에 로컬 알림을 예약한다. 원격 푸시 종단간 확인과는 구분한다.
- 집 Mac에서 Anker PowerConf 입력/출력 장치가 인식되지 않았다. 집 음성 입력·재생을 사용하려면 장치를 다시 연결하고 확인해야 한다.
- 후속 요청으로 운영 서버에 28일 생활 계획 17개를 실제 등록했다. 새 상세 시간표·식단·운동 세트·설명 편집·인사이트 날짜/요일은 빌드 3에 구현하고 시뮬레이터에서 검증했다. 현재 실기기에는 빌드 2가 설치돼 있다. Mac 키체인 승인 후 빌드 3 서명 빌드와 서명 검증은 성공했다. 사용자가 지금 iPhone 연결이 어렵다고 알려 실기기 설치만 보류했다. 설치 파일은 `build/ios/ARIA-1.0-build3.app`에 보관했다. 새 설치가 완료됐는지는 `docs/evaluation/2026-10-23-lifestyle-plan.json`을 확인한다.

이전 날짜의 미설치/미검증 기록은 당시 상태다. 빌드 2 배포 기록은 `docs/evaluation/2026-10-23-lifestyle-release.json`, 후속 생활 계획/빌드 3 상태는 `docs/evaluation/2026-10-23-lifestyle-plan.json`이다.

## 1. Mac과 iPhone 준비

1. iPhone을 Mac에 USB로 연결하고 잠금을 푼다. iPhone의 `이 컴퓨터를 신뢰`를 허용한다.
2. Xcode → Settings → Accounts에서 본인 Apple 계정으로 로그인한다. 비밀번호와 인증 코드는 직접 입력한다.
3. `/Users/leehoseop/dev/aira-home-ai/apps/mobile/ios/AiraHomeAI/AiraHomeAI.xcodeproj`를 연다.
4. 앱 타깃 `AiraHomeAI` → Signing & Capabilities에서 `Automatically manage signing`을 켜고 본인의 Team을 선택한다. 무료 계정이면 `Personal Team`을 사용한다.
5. Xcode 실행 대상에서 연결된 실제 iPhone을 선택한다. 기기 지원 다운로드/페어링이 끝날 때까지 기다린다.
6. 개발자 모드를 요구하면 iPhone 설정 → 개인정보 보호 및 보안 → 개발자 모드를 켜고 재시동 후 확인한다. 이 메뉴는 Xcode와 기기 연결 후 나타날 수 있다. [Apple 개발자 모드 안내](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device).
7. Xcode의 Run(▶)으로 설치한다. 개발자 신뢰 안내가 나오면 iPhone 설정의 VPN 및 기기 관리에서 본인의 개발자 항목을 확인한다.

무료 Personal Team의 프로비저닝은 발급 후 7일에 만료되므로 Xcode에서 다시 빌드·설치해야 한다. 앱을 삭제하지 않고 같은 앱에 덮어 설치한다. [Apple 무료 계정 제한](https://developer.apple.com/help/account/basics/about-your-developer-account).

2026-10-18 이 Mac에서 iPhone 16 Pro(iOS 26.6.1)의 페어링과 개발자 모드 활성화를 확인했다. Personal Team 서명 빌드와 설치가 성공했고, 사용자가 개발자 앱 신뢰 후 실제 앱 실행을 확인했다. Finder에는 보이는데 Xcode에 나타나지 않던 연결은 아이폰 재시동·잠금 해제·재연결 후 정상 인식됐다.

## 2. 앱에 외부 연결 키 등록

전용 연결 파일은 저장소 밖 `/Users/leehoseop/.config/aria/iphone-access.json`에 있다. JSON은 서버 origin, Client ID, Client Secret을 담으며 실제 키를 코드·Git·대화에 복사하지 않는다.

1. 본인 iPhone에 AirDrop 등으로 파일을 직접 전송해 `파일` 앱의 `나의 iPhone`에 저장한다.
2. ARIA 앱 → 오른쪽 위 설정 → `연결 파일 가져오기`를 누르고 JSON을 선택한다.
3. 앱이 HTTPS 주소와 키 형식을 확인하고 해당 서버 origin의 Keychain에 저장한 뒤 연결을 시험한다.
4. 연결 성공을 확인한다. 파일 가져오기 대신 설정의 Client ID / Client Secret에 직접 입력할 수도 있다.
5. 사용자 ID는 집 PC와 같은 값을 사용한다. 사용자 ID는 데이터 구분 값이며, 외부 접근 인증은 Access 키가 담당한다.
6. 가져오기가 끝나면 iPhone에 남은 전달용 JSON은 삭제한다. Mac의 원본은 비공개로 보관한다. 폰을 잃어버리거나 키가 노출되면 Cloudflare에서 해당 Service Token을 비활성화한다.

앱에 연결 키를 내장하지 않는다. 키는 등록한 HTTPS origin에만 전송하며 리다이렉트를 따라가지 않는다. 현재 Windows 일반 브라우저 로그인은 별도 설정 대상이다.

## 3. 실제 사용 확인

1. 홈에서 연결 상태, 오늘 일정, 최근 대화가 보이는지 확인한다.
2. 캘린더에 시험 일정을 추가하고 수정·삭제가 반영되는지 확인한다.
3. Wi-Fi를 끄고 모바일 데이터로 같은 주소의 조회·저장을 확인한다.
4. 연결이 끊긴 상태에서 입력하고 앱을 종료·재실행한 뒤 대기 입력이 남는지 확인한다. 다시 연결되면 `다시 확인`을 누르고 현재 일정/할 일 목록을 확인한다.
5. 같은 요청의 재시도는 서버의 24시간 완료 기록을 사용한다. 결과가 불확실하거나 기록 기간을 넘으면 자동으로 다시 쓰지 않으며 목록 확인을 안내한다.

집 Mac은 켜져 있고 사용자 로그인이 되어 있어야 한다. 중앙 서버·Tunnel·집 음성 클라이언트는 기존 로그인 자동 실행 서비스가 관리한다.

iPhone은 현재 텍스트 입력, 일정 편집, 기록 조회용이다. 집 음성 기능은 PC에서 동작한다. 백그라운드 원격 푸시는 APNs/Firebase와 서명 설정이 별도로 필요하며 아직 실기기에서 검증하지 않았다.

## 4. 완료한 검증

2026-10-05 기본 안정성 검증:

- Swift 단위 테스트 15개: 중단된 응답, 대기 입력과 초안의 분리, 요청 사용자/번호, 연결 파일, Keychain 등.
- iPhone 시뮬레이터 화면 테스트 5개: 일정 CRUD, 탭 이동 후 월 유지, 오프라인 입력 후 앱 재실행, 목표와 집/외출 기록 등.
- 서버 회귀 테스트 39개: 재시도 중복 방지, 사용자 분리, 모바일/음성 동기화, 외부 접근 보안 등.
- 실제 iPhone 대상 무서명 빌드 성공. 운영 서버 재시작 후 로컬/인증된 외부 연결 정상, 무료 AI 정책 유지.

시험 쓰기는 임시 DB에서 진행했다. 2026-10-18 실제 기기 서명·설치를 완료했고 사용자가 연결 파일 등록 후 연결 성공을 확인했다. 실제 LTE 전환과 백그라운드 푸시는 아직 별도 검증 대상이다. 이전 안정성 검증 기록은 `docs/evaluation/2026-10-05-ios-stability.json`에 있다.

2026-10-18 내 사이트 추가 버전은 Swift 단위 테스트 17개와 UI 테스트 3개를 시뮬레이터에서 통과했다. 이 버전의 실기기 업데이트는 아직 완료하지 않았다. 전체 서버·클라이언트 계약 검사는 새 가상환경에서 322개 통과, MLX 선택 검사 1개 건너뜀이었다. 최신 검증 기록은 `docs/evaluation/2026-10-18-repository-validation.json`에 있다.

## 최신 빌드 4 설치 재개

보관된 빌드 3은 이전 화면이다. 10/24 시작일과 폴더 이름 변경이 포함된 최신 소스를 먼저 서명 빌드해야 한다. iPhone 16 Pro를 연결하고 잠금을 푼 뒤 아래 첫 명령을 실행한다. Mac Keychain 승인이 나오면 사용자가 직접 허용한다. **BUILD SUCCEEDED를 확인한 뒤에만** 설치·실행 명령을 순서대로 수행한다. 프로필 만료(2026-10-30 02:46 KST) 뒤에는 새 프로필도 필요하다. 기존 앱 위에 설치하며, 실제 설치 조회 전에는 완료로 표시하지 않는다.

```sh
DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcodebuild build -project apps/mobile/ios/AiraHomeAI/AiraHomeAI.xcodeproj -scheme AiraHomeAI -destination 'generic/platform=iOS' -derivedDataPath /tmp/aria-folder-device-build-20261023 -allowProvisioningUpdates
DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcrun devicectl device install app --device 00008140-00120CE60A53001C /tmp/aria-folder-device-build-20261023/Build/Products/Debug-iphoneos/AiraHomeAI.app
DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer xcrun devicectl device process launch --device 00008140-00120CE60A53001C --terminate-existing com.hoseop.AiraHomeAI
```
