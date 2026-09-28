# ARIA iOS 현재 구조와 기능

> 기준일: 2026-09-28
> 코드 기준 경로: `apps/mobile/ios/AiraHomeAI`
> 목적: 다음 AI 작업자가 iOS 전체를 다시 스캔하지 않고 구조, 연결 상태, 위험 요소를 빠르게 파악하게 한다.

## 1. 가장 먼저 읽을 요약

- 앱은 SwiftUI 네이티브 앱이며 iOS 17.0 이상을 대상으로 한다.
- 앱 진입점은 `AiraHomeAIApp.swift`, 루트 화면은 `ContentView.swift`다.
- 하단 탭은 `ARIA / 캘린더 / 타임라인 / 인사이트 / 목표` 5개다.
- 중앙 FastAPI 서버와 HTTP/SSE로 통신하며 기본 주소는 `http://localhost:8000/`이다.
- 실제 iPhone에서는 `localhost`가 iPhone 자신을 뜻하므로 설정에서 Mac mini의 같은 Wi-Fi IP를 넣어야 한다.
- 일정/대화 화면 데이터는 아직 `[String: Any]` 중심이지만 오늘 건강 상태와 진행 중 수면은 typed `Decodable` DTO로 파싱한다.
- 텍스트 AI 대화, 오늘 요약, 일정 조회, 캡처, 인사이트, 장기 기억 UI가 있다.
- 인사이트 탭 상단은 물·몸무게·체감 컨디션·취침/기상을 직접 기록하는 `오늘 상태` 허브다.
- 홈에는 계산 컨디션/체감 컨디션, 물, 몸무게, 최근 수면을 보여주는 상태 스트립이 있다.
- iOS 자체 음성 입력/STT/TTS/웨이크워드는 없으며 설정 화면도 이를 정확히 구분해 표시한다.
- 알림 권한 요청, APNs 등록, 조건부 Firebase Messaging 토큰 교환, 알림 action 딥링크가 구현됐다. 실제 원격 푸시에는 Firebase 패키지/설정 파일과 Apple capability가 추가로 필요하다.
- URL 정규화/검증 Swift 테스트와 iOS-서버 기억/SSE 계약 Python 테스트가 있다.

## 2. 기술 및 빌드 정보

| 항목 | 현재 값 |
|---|---|
| UI | SwiftUI |
| 상태 관리 | `ObservableObject`, `@StateObject`, `@ObservedObject`, `@Published` |
| 비동기 | Swift Concurrency (`Task`, `async/await`, `AsyncThrowingStream`) |
| 네트워크 | `URLSession`, JSON, SSE |
| 로컬 저장 | `UserDefaults` (서버/프로필/표시 설정, 처리 대기 캡처) |
| 최소 iOS | 17.0 |
| Swift 설정 | Swift 5.0 |
| Bundle ID | `com.hoseop.AiraHomeAI` |
| 표시 이름 | ARIA |
| 외부 패키지 | Xcode 프로젝트상 별도 Swift Package 의존성 없음 |
| 로컬 네트워크 | `NSAllowsLocalNetworking`, `NSLocalNetworkUsageDescription` 설정됨 |

앱 타깃은 iOS 17.0이지만 테스트 타깃의 deployment target은 26.4로 기록되어 있다. 의도된 값인지 Xcode에서 확인이 필요하다.

## 3. 실행 구조

```text
AiraHomeAIApp
  └─ ContentView
      ├─ AriaViewModel (홈, 대화, 캡처가 공유)
      ├─ HomeView
      ├─ ScheduleView ─ DayViewModel
      ├─ DayView ───── DayViewModel
      ├─ InsightView ─ InsightViewModel
      ├─ GoalsView ─── GoalsViewModel
      └─ SettingsView
          └─ MemoryView ─ MemoryViewModel

각 ViewModel
  └─ AriaAPI
      └─ FastAPI 중앙 서버 (`apps/server/main.py` + `/api` router)
```

`AriaViewModel`은 `ContentView`가 한 번 생성하여 홈과 캡처 시트에 공유한다. 반면 흐름, 오늘, 인사이트, 기억은 화면마다 독립 ViewModel을 생성한다.

## 4. 화면별 기능 상태

### 4.1 ARIA 홈 — `HomeView.swift`

구현된 기능:

- `/api/today`를 읽어 오늘 일정, 미완료 할 일, 대기 알람을 요약한다.
- `/server/chat/history`를 읽어 최근 대화를 최대 5개 보여준다.
- 텍스트 입력을 `/server/assistant/stream`에 보내고 SSE 델타를 실시간 카드에 반영한다.
- 급한 다음 일정, 오늘 일정/알람/할 일, 처리 대기 캡처, 최근 응답을 한 영역에 모은다.
- 설정 화면과 빠른 캡처 시트를 연다.
- 홈에서 할 일 완료용 ViewModel 메서드는 존재하지만 현재 보이는 홈 카드에는 완료 액션이 연결되어 있지 않다.

주의:

- 인사말은 설정의 표시 이름을 사용한다.
- 상단 상태는 실제 서버 연결 상태(`확인 중 / 연결됨 / 오프라인`)를 표시한다.
- 마이크처럼 보이던 빠른 캡처 버튼은 실제 역할에 맞는 작성 아이콘과 접근성 레이블을 사용한다.
- 서버 오프라인이고 캐시도 없으면 홈 상태 문구에서 설정 확인을 안내한다.

### 4.2 흐름(월간) — `ScheduleView.swift`

구현된 기능:

- 월간 달력, 이전/다음 월 이동, 날짜 선택, 날짜별 일정 점 표시.
- 선택 날짜의 일정 목록 조회.
- 오늘을 선택했을 때만 오늘의 할 일과 알람을 미니 아젠다에 함께 표시.

주의:

- 월별 점 데이터는 표시 월의 첫날부터 마지막 날까지 정확한 범위로 조회한다.
- 오늘이 아닌 날짜에는 `/api/today`를 합치지 않아 오늘 할 일/알람이 다른 날짜에 섞이지 않는다.
- 빠른 월/날짜 이동 시 이전 네트워크 요청을 취소해 늦은 응답이 현재 화면을 덮지 않는다.
- 일정 행의 chevron은 표시만 있고 상세/수정 화면으로 이동하지 않는다.
- 일정 생성·수정·삭제 UI는 없다.

### 4.3 오늘의 라인 — `DayView.swift`

구현된 기능:

- 현재 날짜의 일정, 알람, 할 일을 06:00~23:00 세로 타임라인으로 표시.
- 현재 시각 위치와 서버 일정/알람/할 일의 색상 구분.

주의:

- 이 탭에는 날짜 변경 UI가 없어 사실상 오늘 전용이다.
- 할 일은 실제 시각이 아니라 120pt 간격의 임의 위치로 배치한다.

### 4.4 인사이트 — `InsightView.swift`

구현된 기능:

- `/server/planning/today`, `/api/sleep/stats`, `/api/today`, `/api/report/weekly`를 병렬 호출한다.
- 컨디션, 수면 평균/패턴, 수분, 오늘 할 일 부하, 서버 신호 또는 주간 리포트를 시각화한다.
- 상단 상태 허브에서 물 한 잔, 몸무게, 체감 컨디션 1~10점, 취침/기상을 직접 기록한다.
- 상태 허브는 typed DTO를 사용하며 인사이트 일부 API가 실패해도 성공한 상태 데이터는 계속 표시한다.
- pull-to-refresh와 기록 성공/실패 피드백을 제공한다.

주의:

- 네 요청은 병렬 실행하며 일부가 실패해도 성공한 데이터로 나머지 인사이트를 표시한다.
- 인사이트는 서버 계산 결과를 보여주는 클라이언트이며 iOS에서 자체 AI 분석을 하지 않는다.
- 몸무게·컨디션 입력은 검증 후 저장하고, 취침 시작은 중복 요청에도 안전하게 동작한다.

### 4.5 목표 — `GoalsView.swift`

- 웹·Obsidian·음성·앱이 공유하는 `/api/goals` 목표를 표시한다.
- 목표 추가, 25/50/75% 진행 기록, 완료, 삭제를 지원한다.
- 상기는 기본 비활성이며 사용자가 직접 켠 목표만 간격과 시각에 맞춰 알린다.
- 상기를 끄거나 목표를 잠시 멈췄다가 다시 시작할 수 있다.
- 완료한 목표는 별도 영역에 남고 상기는 자동 종료된다.

### 4.6 설정 — `SettingsView.swift`, `AppSettings.swift`

실제로 동작하는 항목:

- 서버 URL 저장, 정규화, 초기화, `/health` 연결 테스트.
- 홈 표시 이름과 사용자 ID 저장.
- 실제 기기에서 localhost 사용 시 경고.
- 장기 기억 관리 시트 열기.
- 취침 브리핑 표시와 진동 피드백 설정을 영속화하고 실제 화면/성공·실패 피드백에 반영.
- 현재 알림 권한 상태 표시와 권한 요청.
- iPhone 텍스트 입력과 PC 음성 클라이언트의 책임을 구분해 표시.
- 현재 로컬 우선 비용 모드와 “유료 AI는 명시적 요청만” 정책을 실제 런타임에 맞게 표시.

### 4.7 빠른 캡처 — `CaptureView.swift`

- 입력을 앱 메모리의 `pendingCaptures`에 먼저 넣는다.
- 전송 시 `/server/capture`가 NLP로 처리하며, 확신이 낮으면 `[캡처] ...` 할 일로 저장한다.
- 전송 성공 후 대기 목록에서 제거하고 홈 오늘 데이터를 갱신한다.
- 처리 대기 캡처는 `UserDefaults`에 최대 50개까지 보존되어 앱 재시작 후 다시 전송할 수 있다.
- 캡처 요청은 현재 `AppSettings.userId`를 명시적으로 전달한다.

### 4.8 장기 기억 — `MemoryView.swift`

- 카테고리 필터, 개별 삭제 확인, 전체 삭제 확인 UI가 있다.
- API는 `/api/memory`, `DELETE /api/memory/{key}`, `DELETE /api/memory`에 연결된다.

- 서버가 안정적인 문자열 `id`를 반환하며 iOS는 구버전 서버를 위해 `key` fallback도 지원한다.
- 기억 key는 path component로 percent-encoding하고 userId는 `URLQueryItem`으로 전송한다.
- 삭제 실패 시 항목을 잘못 제거하지 않고 오류를 화면에 보여준다.
- pull-to-refresh를 지원한다.

### 4.9 보조 화면 내비게이션

- 홈 빠른 동작에서 `BriefingView`와 `ConversationsView`를 연다.
- 두 sheet 모두 명시적 닫기 버튼과 swipe dismiss를 지원한다.
- `TabView`가 탭 화면 상태를 유지하고 기존 커스텀 하단 탭바는 그대로 사용한다.

## 5. iOS가 실제 호출하는 서버 API

| 메서드/경로 | iOS 사용처 | 상태 |
|---|---|---|
| `GET /health` | 설정 연결 테스트 | 사용 중 |
| `GET /api/today` | 홈, 날짜 요약, 인사이트 | 사용 중 |
| `GET /api/events` | 월간/일간 일정 | 사용 중 |
| `PATCH /api/tasks/{id}/done` | 홈 할 일 목록 | 사용 중 |
| `POST /server/capture` | 빠른 캡처 | 현재 userId로 사용 중 |
| `POST /server/assistant/stream` | 홈 텍스트 대화 | 사용 중 |
| `GET /server/chat/history` | 홈/대화 데이터 | 사용 중 |
| `GET /server/planning/today` | 인사이트 | 사용 중 |
| `GET /api/sleep/stats` | 인사이트 | 사용 중 |
| `GET /api/sleep/active` | 상태 허브 | 사용 중 |
| `POST /api/sleep/start` | 상태 허브 취침 버튼 | 사용 중 |
| `POST /api/sleep/end` | 상태 허브 기상 버튼 | 사용 중 |
| `POST /api/health/weight` | 상태 허브 몸무게 입력 | 사용 중 |
| `POST /api/health/water` | 상태 허브 물 +1 | 사용 중 |
| `POST /api/health/condition` | 상태 허브 체감 컨디션 | 사용 중 |
| `GET /api/report/weekly` | 인사이트 | 사용 중 |
| `GET /api/memory` | 기억 목록 | 사용 중 |
| `DELETE /api/memory/{key}` | 기억 개별 삭제 | 연결됨, URL 인코딩 필요 |
| `DELETE /api/memory` | 기억 전체 삭제 | 연결됨 |
| `GET /server/briefing/*` | 숨은 BriefingView | API 연결, 진입 경로 없음 |
| `POST /api/device/register` | AppDelegate | 등록 흐름 미완성 |

`AriaAPI.swift`에 있으나 활성 UI에서 사용하지 않는 주요 메서드: task 생성/목록, alarm 목록/삭제, condition 단독 조회, 비스트리밍 assistant 응답.

## 6. AI 대화 데이터 흐름

```text
홈 텍스트 입력
  → AriaViewModel.send
  → POST /server/assistant/stream
     body: user_text, user_id, session_id
  → 서버가 SSE로 `data: {"delta":"..."}` 전송
  → iOS가 delta를 누적해 응답 카드 갱신
  → 완료 후 /server/chat/history 재조회
```

- `sessionId`는 `AriaViewModel` 생성 시 UUID로 만들고 해당 앱 실행 중 문맥 연결에 쓴다.
- 클라이언트는 서버에 과거 history를 직접 보내지 않는다. 서버가 DB에서 최근 이력을 읽는다.
- 서버가 응답에 `client_action`을 포함해도 iOS SSE 파서는 `delta`만 읽으므로 모바일 딥링크/URL 액션은 실행하지 않는다.
- 서버 스트림은 룰/NLP만 fast path로 먼저 확인하고 일반 대화는 OpenAI 스트림을 한 번만 호출한다.
- 청크 경계에 걸친 `MEMORY`/`SAVE` HTML 마커도 SSE로 노출되지 않도록 서버가 필터링한다.

## 7. 네트워크와 보안 상태

- 개발 편의를 위해 로컬 HTTP 통신을 허용한다.
- 인증 헤더, 사용자 로그인, API 토큰, TLS 고정은 없다.
- `userId`는 인증된 계정이 아니라 사용자가 설정에서 입력하는 단순 데이터 분리 키다.
- 기본 URL은 시뮬레이터/서버 동시 실행에는 맞지만 실제 iPhone에는 맞지 않는다.
- `[String: Any]` 중심 응답 파싱은 여전히 계약 변경을 컴파일 시점에 잡지 못한다.
- URL과 query는 공통 `URLComponents` 경로를 사용하며 서버 오류 `detail`을 사용자 메시지로 전달한다.
- 운영 또는 외부망 노출 전에는 HTTPS, 인증/인가, typed DTO가 필요하다.

## 8. 푸시 알림 현재 상태

있는 것:

- `UNUserNotificationCenterDelegate` 설정.
- 설정 화면에서 권한 요청 및 현재 상태 확인.
- 이미 허용된 사용자는 앱 시작 시 원격 알림 등록 갱신.
- 포그라운드 배너/소리/배지 표시 콜백.
- APNs 토큰을 FCM registration token으로 교환한 뒤에만 서버에 등록하는 조건부 코드.
- 알림 action의 브리핑/일정/오늘/인사이트/설정 딥링크.

없는 것 또는 불완전한 것:

- Xcode Push Notifications capability가 활성화됐다는 근거.
- Firebase Messaging Swift Package와 `GoogleService-Info.plist` 실제 프로젝트 설정.
- 유료 Apple Developer Team의 APNs 서명/프로비저닝 검증.

## 9. 현재 우선순위 기술 부채

### 해결된 P0

1. 기억 API `id` 계약 불일치 해결.
2. 캡처 userId 고정 문제 해결.
3. SSE 비스트리밍 선행 호출과 중복 GPT 위험 해결.

### P1 — 출시/실기기 완성에 필요한 항목

1. Firebase 패키지/설정 파일, Push capability, 실제 APNs/FCM 실기기 검증.
2. 오늘 상태 DTO에 이어 일정·할 일·알람·대화까지 typed `Codable` DTO 확대.
3. 일정/할 일/알람 생성·수정·삭제 UI 완성.
4. 서버 URL 인증 및 운영 HTTPS 설계.

### P2 — 정확도와 UX 개선

1. 일정 행 상세/편집 화면과 일정·알람 CRUD UI.
2. 날짜 계산과 ViewModel request cancellation 테스트 확대(런타임 취소 로직은 적용됨).
3. 앱 내 처리 대기 캡처의 자동 재시도 정책.

## 10. 테스트와 검증

- `AiraHomeAITests.swift`에 서버 URL 정규화/검증과 localhost 테스트가 있다.
- 오늘 상태 typed DTO 디코딩과 체중/수면 표시 포맷 Swift 테스트가 있다.
- `tests/test_mobile_health_contract.py`가 몸무게·체감 컨디션·취침/기상 API의 저장 계약과 범위 검증을 확인한다.
- `tests/test_ios_server_contract.py`가 기억 id 계약, SSE fast path, 숨김 마커 필터와 단일 OpenAI 호출을 검증한다.
- UI 테스트는 여전히 Xcode 템플릿 수준이며 날짜/ViewModel 테스트 확대가 필요하다.
- Windows 환경에서는 Xcode 빌드가 불가능하다. 최종 iOS 검증은 macOS에서 다음 순서로 해야 한다.

```text
1. Xcode에서 AiraHomeAI.xcodeproj 열기
2. 서명 Team과 capability 확인
3. iOS 17+ 시뮬레이터 빌드/실행
4. 설정에서 서버 URL 입력 후 /health 테스트
5. 홈 → 대화 → 캡처 → 흐름 → 오늘 → 인사이트 → 기억 순서로 점검
6. 실제 iPhone에서는 Mac mini와 같은 Wi-Fi 및 로컬 네트워크 권한 확인
```

## 11. 파일 책임 지도

| 파일 | 책임 |
|---|---|
| `AiraHomeAIApp.swift` | 앱 진입, AppDelegate, 알림 delegate |
| `ContentView.swift` | 루트 탭, 공유 `AriaViewModel`, 캡처 시트 |
| `AppSettings.swift` | 서버 URL/userId 저장 및 정규화 |
| `AriaAPI.swift` | 전체 HTTP/SSE 클라이언트 |
| `AriaViewModel.swift` | 홈/대화/캡처, 일간/월간, 인사이트 ViewModel |
| `PersonalStatusViewModel.swift` | 오늘 건강 상태 조회, 물·몸무게·컨디션·수면 mutation |
| `HomeView.swift` | 홈 대시보드와 텍스트 composer |
| `ScheduleView.swift` | 월간 달력과 선택일 아젠다 |
| `DayView.swift` | 오늘 세로 타임라인 |
| `InsightView.swift` | 7일 인사이트 시각화와 응답 파싱 |
| `GoalsView.swift` | 목표 목록/진행률/상기 동의/완료 관리 |
| `CaptureView.swift` | 빠른 입력과 임시 대기 큐 |
| `MemoryView.swift` | 장기 기억 목록/필터/삭제 |
| `SettingsView.swift` | 연결, userId, 서버 주소, 정적 설정 표시 |
| `BriefingView.swift` | 브리핑 화면(현재 진입 경로 없음) |
| `ConversationsView.swift` | 전체 대화 화면(현재 진입 경로 없음) |
| `AriaTheme.swift` | 색상, 폰트, 공용 카드/헤더 |
| `AriaPresenceOrb.swift` | 홈의 ARIA 오브 애니메이션 |

## 12. 이 문서 업데이트 규칙

iOS 변경 PR/작업에서 아래 중 하나가 바뀌면 이 문서도 같은 작업에서 갱신한다.

- 탭/화면/내비게이션 추가 또는 삭제.
- `AriaAPI` 메서드, 경로, 요청/응답 키 변경.
- ViewModel의 데이터 소유권이나 영속화 방식 변경.
- iOS target, capability, package dependency, Info.plist 변경.
- “미완성/정적 표시” 기능이 실제로 연결됨.
- 위 P0/P1/P2 항목이 해결되거나 새 문제가 발견됨.

문서를 수정할 때는 기준일을 바꾸고, 구현 상태를 반드시 `사용 중 / 연결됐지만 미노출 / 골격만 있음 / 미구현` 중 하나로 구분한다.
