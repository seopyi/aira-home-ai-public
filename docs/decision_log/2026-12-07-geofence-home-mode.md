# 집/외출 모드: 버튼을 설정 맨 위로 되살리고, 집 반경 지오펜싱으로 자동 전환한다

- 날짜: 2026-12-07 · 상태: accepted · 브랜치: `feat/geofence-home-mode`
- 관련 코드: `apps/mobile/ios/AiraHomeAI/AiraHomeAI/HomeGeofence.swift`, `HomeModeView.swift`, `SettingsView.swift`, `Info.plist`

## Problem / Evidence

- 서버 `aria_core/home_audio.py`는 모드가 `away`면 맥미니 음성·알람 소리를 모두 끈다. 사용자가 외출 모드에 머물러 아침 기상 알람이 울리지 않았다.
- 모드 버튼(`HomeModeCard`)은 `TodayStatusView`에만 있고, 그 화면은 3탭 개편 뒤 설정 > 더 보기 > 오늘 상태 안쪽으로 밀려 사실상 찾을 수 없었다.
- 사람이 매번 버튼을 눌러야 하는 구조 자체가 "깜빡하면 알람이 안 울림"이라는 실패를 만든다.

## Goal / Requirements

- 버튼은 바로 찾을 수 있는 곳에 둔다.
- 집 반경을 드나들면 앱이 꺼져 있거나 폰이 잠겨 있어도 서버 모드가 바뀐다.
- 집 좌표는 기기에만 둔다(서버로 보내지 않는다).
- 기존 기기 토큰 경로(`AriaAPI.makeRequest`, 범위 `home`)를 그대로 쓴다. 아이폰 프리셋은 `USER_SCOPES`라 `home`이 이미 들어 있어 서버 변경은 없다.

## Alternatives

1. **`CLCircularRegion` 지역 모니터링 (선택)**: 경계를 넘을 때만 OS가 앱을 깨운다. 배터리 부담이 거의 없고 `UIBackgroundModes`도 필요 없다. 대신 정확도가 수십~수백 m이고 통지가 몇 분 늦을 수 있다.
2. **계속 위치 추적(`startUpdatingLocation` + 백그라운드 위치 모드)**: 빠르고 정확하지만 배터리를 크게 쓰고 상태 표시줄 위치 표시가 계속 뜬다. 집 출입 판단에는 과하다.
3. **집 Wi-Fi 연결 감지 / 단축어 자동화**: Wi-Fi SSID 읽기는 별도 권한·엔타이틀먼트가 필요하고, 단축어는 사용자가 직접 설정해야 해서 앱 안에서 끝나지 않는다.

## Decision / Trade-offs

- 지역 모니터링을 쓴다. 반경 기본 150m(100~1000m 조절). 들어오면 `home`, 나가면 `away`.
- **수동 버튼과의 규칙**: 수동으로 누른 모드는 다음 경계 이벤트까지 유지한다. 지역 모니터링은 경계를 넘을 때만 알려 주므로 별도 "수동 우선" 상태를 두지 않아도 이 규칙이 자연히 성립한다. 같은 이벤트가 연달아 오면(iOS 중복 통지) 두 번째는 무시한다.
- 판단 로직은 `GeofencePolicy`(순수 함수)로, 위치 API는 `RegionMonitoring` 프로토콜로 분리해 목으로 테스트한다.
- 백그라운드 재실행에 대비해 `AppDelegate.didFinishLaunching`에서 `HomeGeofence.shared.start()`로 델리게이트를 즉시 만들고, 요청은 `beginBackgroundTask` 안에서 보낸다.
- 버튼 카드와 자동 전환 카드는 설정 화면 맨 위 "집 / 외출" 절에 둔다. 설정은 3탭 중 하나라 항상 두 번 안에 닿는다.
- **비용**: "항상 허용" 권한을 받아야 한다(사용자가 거부하면 잠금 상태에서 동작 안 함). 서버 요청이 실패하면 재시도 큐가 없어 그 전환은 놓친다(메시지로만 알림). 경계 근처에서 GPS가 흔들리면 들락날락 전환이 생길 수 있다.

## User Contribution / AI Assistance

- 사용자: 외출 모드에 갇혀 알람이 안 울린다는 문제 제기, 지오펜싱 방향과 "좌표는 기기에만" 조건 결정.
- AI(Claude): 화면 위치 선정, 정책·프로토콜 분리 설계, 구현·테스트·문서.

## Verification / Result

- `xcodebuild ... -only-testing:AiraHomeAITests test` → `TEST SUCCEEDED` (iPhone 18 Pro 시뮬레이터). 새 테스트 `HomeGeofenceTests` 2개 통과(정책 표, 목 모니터로 나감→들어옴 전송·중복 무시·끄면 모니터 해제).
- 시뮬레이터 위치 변경·실기기 출입 확인은 하지 않았다. 실제 폰에서 사용자가 확인해야 한다.
