# ARIA iPhone 설치 안내

기준일: 2026-10-18. SwiftUI 네이티브 앱이며 iOS 17 이상이 필요하다. 서버 주소는 `https://aria.hoseop.dev/`다.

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
