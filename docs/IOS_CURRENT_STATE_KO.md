# ARIA iOS 현재 구조와 기능

> 기준일: 2026-10-18
> 코드 기준 경로: `apps/mobile/ios/AiraHomeAI`
> 목적: 다음 AI 작업자가 iOS 전체를 다시 스캔하지 않고 구조, 연결 상태, 위험 요소를 빠르게 파악하게 한다.

## 1. 가장 먼저 읽을 요약

- 앱은 SwiftUI 네이티브 앱이며 iOS 17.0 이상을 대상으로 한다.
- 앱 진입점은 `AiraHomeAIApp.swift`, 루트 화면은 `ContentView.swift`다.
- 하단 탭은 `ARIA / 캘린더 / 타임라인 / 인사이트 / 목표 / 내 사이트` 6개다.
- `내 사이트`는 **사용 중**: My website의 요약 카드와 상세에서 수집 출처 상태, 앞으로 30일 행사/공식 링크, 최근 수집 소식을 읽는다. 내부 사이트 주소와 원본 대시보드는 앱에 넘기지 않으며 `GET /api/sites`의 정리된 응답만 사용한다. `아리아에게 현황 물어보기`는 홈에서 기존 현황 조회 명령을 전송하며 작성 중 초안을 바꾸지 않는다.
- 중앙 FastAPI 서버와 HTTP/SSE로 통신하며 기본 주소는 `https://aria.hoseop.dev/`이다.
- 외부 연결에는 설정의 `연결 파일 가져오기`로 전용 Access 키를 등록한다. 실제 iPhone 설치 절차는 `docs/IOS_INSTALL_KO.md`를 따른다.
- 일정/대화 화면 데이터는 아직 `[String: Any]` 중심이지만 오늘 건강 상태와 진행 중 수면은 typed `Decodable` DTO로 파싱한다.
- 텍스트 AI 대화, 오늘 요약, 일정 조회, 캡처, 인사이트, 장기 기억 UI가 있다.
- 인사이트 탭 상단은 물·몸무게·체감 컨디션·취침/기상을 직접 기록하는 `오늘 상태` 허브다.
- 홈에는 계산 컨디션/체감 컨디션, 물, 몸무게, 최근 수면을 보여주는 상태 스트립이 있다.
- iOS 자체 음성 입력/STT/TTS/웨이크워드는 의도적으로 구현하지 않는다. 사용자는 모바일 텍스트 입력·편집과 집 PC 전용 음성을 요구했다.
- 캘린더 일정 추가·행 선택 후 수정·삭제는 `EventEditorView`와 중앙 CRUD API를 사용한다. 서버 저장 성공 후에만 닫히고, 실패하면 입력을 보존한다.
- 홈·캘린더·타임라인은 활성 화면에서 갱신하고 앱이 활성화될 때도 다시 읽는다. 홈은 실패 시 최대 60초까지 간격을 늘리며 PC의 최신 대화도 반영한다. 숨은 탭은 주기 조회를 멈춘다.
- 홈의 ‘집 아리아’에서 집/외출을 서버에 저장한다. 외출 중에는 집 음성·웨이크 응답을 차단하고 재생 중 음성도 중단한다. 앱과 집 PC는 같은 사용자 ID를 사용해야 한다.
- 목표 상세에서 확인 주기(1~30일), 한국 시각, 집 음성/모바일/둘 다를 편집하고 진행 내용·오늘 쉼을 기록한다. 목표 화면은 활성 상태에서 5초마다 갱신한다.
- Cloudflare Access Client ID/Secret을 서버 HTTPS origin별 iPhone Keychain에 저장하고 GET/POST/PATCH/DELETE/SSE 모두에 인증 헤더를 보낸다. 다른 origin으로의 리다이렉트는 따라가지 않는다.
- 알림 권한 요청, APNs 등록, 조건부 Firebase Messaging 토큰 교환, 알림 action 딥링크가 구현됐다. 실제 원격 푸시에는 Firebase 패키지/설정 파일과 Apple capability가 추가로 필요하다.
- 대화·캡처 대기 입력과 초안은 서버/사용자별로 보존한다. 재시도는 같은 요청 번호로 보내며 자동으로 쓰기 요청을 반복하지 않는다.
- 2026-10-05 Swift 테스트 15개, 시뮬레이터 UI 테스트 5개, 서버 회귀 테스트 39개와 실제 iPhone 대상 무서명 빌드를 통과했다. 당시 실기기 설치/서명은 미검증이었다.
- 2026-10-18 iPhone 16 Pro(iOS 26.6.1)에 Personal Team 서명·설치를 완료했고 사용자가 개발자 신뢰, 앱 실행과 연결 파일 등록 후 서버 연결 성공을 확인했다. 실제 LTE 전환과 원격 푸시는 별도 검증 대상이다.

## 2. 기술 및 빌드 정보

| 항목 | 현재 값 |
|---|---|
| UI | SwiftUI |
| 상태 관리 | `ObservableObject`, `@StateObject`, `@ObservedObject`, `@Published` |
| 비동기 | Swift Concurrency (`Task`, `async/await`, `AsyncThrowingStream`) |
| 네트워크 | `URLSession`, JSON, SSE |
| 로컬 저장 | `UserDefaults` (설정, 서버/사용자별 대기 입력·초안), Keychain (Access 키) |
| 최소 iOS | 17.0 |
| Swift 설정 | Swift 5.0 |
| Bundle ID | `com.hoseop.AiraHomeAI` |
| 표시 이름 | ARIA |
| 외부 패키지 | Xcode 프로젝트상 별도 Swift Package 의존성 없음 |
| 로컬 네트워크 | `NSAllowsLocalNetworking`, `NSLocalNetworkUsageDescription` 설정됨 |

앱·단위 테스트·UI 테스트 타깃의 iOS deployment target은 모두 17.0이다. macOS/xrOS용 잔여 설정의 26.4 값과 구분해야 한다.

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
- `HomeModeCard`에서 ‘집에 있어요 / 외출 중’을 바꾼다. 서버 저장 성공 후에만 상태를 적용하고 실패하면 오류와 마지막 확인 상태를 유지한다.
- 홈에서 할 일 완료용 ViewModel 메서드는 존재하지만 현재 보이는 홈 카드에는 완료 액션이 연결되어 있지 않다.

주의:

- 인사말은 설정의 표시 이름을 사용한다.
- 상단 상태는 실제 서버 연결 상태(`확인 중 / 연결됨 / 오프라인 / 인증 필요`)를 표시한다. 인증 실패 시 연결 설정을 열 수 있다.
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
- 탭 이동 후에도 선택한 월/날짜를 유지한다. 서버/사용자 변경 시에는 화면 데이터와 대기 입력을 해당 범위로 바꾼다.
- 일정 추가 버튼과 일정 행은 `EventEditorView`를 연다. 제목/시작/종료/종일/장소/메모를 편집하고 삭제를 확인할 수 있다.
- 날짜·시간은 한국 시간으로 저장한다. 서버는 빈 제목/잘못된 날짜/역전된 시간 범위와 다른 user_id의 수정·삭제를 거부한다.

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
- ‘진행 기록 · 확인 설정’은 `GoalDetailSheet`를 연다. 간격·시각·전달 방법을 저장하면 서버가 다음 확인 시각과 알람을 함께 갱신한다.
- ‘집에 있을 때 음성’은 외출 중 확인 한 건을 대기시킨다. 귀가 후 오전 8시~밤 10시 사이에 확인하며 여러 목표를 최소 30분 간격으로 말한다. 과거 날짜별 알림을 쌓지 않는다.
- ‘모바일에서 확인’은 집 음성을 내지 않고 목표 카드에 확인 요청을 표시한다. 백그라운드 원격 푸시는 기존 APNs/FCM 설정이 있어야 한다.
- 오늘 진행 또는 ‘오늘은 쉬었어요’를 저장하면 대기 요청을 해제하고 다음 확인을 기록 시점부터 다시 계산한다. 보고하지 않은 공부 시간·진행률을 추측하지 않는다.

### 4.6 설정 — `SettingsView.swift`, `AppSettings.swift`

실제로 동작하는 항목:

- 서버 URL 저장, 정규화, 초기화, `/health` 연결 테스트.
- `연결 파일 가져오기`로 64 KiB 이하 JSON의 HTTPS origin과 Access 키를 검증하고 Keychain에 저장한 뒤 연결을 확인한다. 키 저장/삭제는 홈 연결 상태에도 반영한다.
- 홈 표시 이름과 사용자 ID 저장.
- 실제 기기에서 localhost 사용 시 경고.
- 장기 기억 관리 시트 열기.
- 취침 브리핑 표시와 진동 피드백 설정을 영속화하고 실제 화면/성공·실패 피드백에 반영.
- 현재 알림 권한 상태 표시와 권한 요청.
- iPhone 텍스트 입력과 PC 음성 클라이언트의 책임을 구분해 표시.
- 실제 서버 상태에서 무료 로컬 모드와 유료 AI 차단 여부를 표시한다. 현재 운영은 무료 전용이고 클라우드 fallback을 차단한다.

### 4.7 빠른 캡처 — `CaptureView.swift`

- 입력을 서버/사용자별 `PendingInputStore`에 먼저 보존하고 `pendingCaptures`에 표시한다. 대화 입력도 같은 대기 목록에 보존한다.
- 전송 시 `/server/capture`가 NLP로 처리하며, 확신이 낮으면 `[캡처] ...` 할 일로 저장한다.
- 전송 성공 후 대기 목록에서 제거하고 홈 오늘 데이터를 갱신한다.
- 처리 대기 입력은 최대 50개까지 보존하고 가득 차면 새 입력을 거부한다. 이전 입력을 조용히 버리지 않는다. 앱 재시작 후 사용자가 다시 확인할 수 있다.
- 요청 생성 시점의 서버/사용자와 UUID를 사용한다. 결과가 불확실한 경우 기존 목록 확인을 안내하고, 서버의 24시간 영수증 기간을 넘은 요청은 재전송하지 않는다.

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
- 커스텀 하단 탭바와 지연 생성·상태 보존 패널로 여섯 화면을 직접 선택한다. 시스템 TabView의 5개 초과 `More` 내비게이션을 만들지 않는다. 열린 화면은 상태를 유지하며 숨은 화면은 터치/접근성에서 제외하고 주기 조회를 멈춘다. 각 화면은 다시 선택될 때 최신 데이터를 읽는다.

### 4.10 내 사이트 — `SitesView.swift`

- **사용 중**: 별도 탭의 목록 → 사이트 상세. 현재 연결 대상은 My website 한 개다.
- `SitesViewModel`은 타입이 있는 DTO로 `GET /api/sites`를 읽고 서버/사용자 변경 전의 응답을 버린다. 화면 활성화·당겨서 새로고침·도구 막대 새로고침, 활성 탭에서만 30초 주기로 갱신한다.
- 최초 통신 실패는 재시도를 표시한다. 이후 통신 실패는 마지막 결과와 갱신 실패 안내를 함께 표시한다. 서버가 수집기 오프라인/연동 꺼짐/조회 불가를 응답하면 건수는 `—`이며 이전 행사·소식을 최신인 것처럼 재사용하지 않는다.
- 사이트 상태, 출처 정상/전체, 예정 행사, 수집 소식 건수와 아리아 조회 시각을 표시한다. 상세는 사이트 집계 기준 시각, 확인이 필요한 출처 우선 목록, 앞으로 30일 행사와 최근 수집 소식이다. 행사 조회가 개인 일정 등록을 수행하지 않는다.
- 모바일은 기존 중앙 서버 인증만 사용한다. My website의 로컬 주소·내부 설정·모의계좌 원본을 전달하지 않는다. 사이트 수정·수집기 재실행·개발 작업 위임은 미구현이다.

## 5. iOS가 실제 호출하는 서버 API

| 메서드/경로 | iOS 사용처 | 상태 |
|---|---|---|
| `GET /health` | 설정 연결 테스트 | 사용 중 |
| `GET /api/home-mode?user_id=...` | 홈 집/외출 조회 | 사용 중 |
| `GET /api/sites` | 연결 사이트 현황·출처·예정 행사·수집 소식 | 사용 중 |
| `PATCH /api/home-mode?user_id=...` | 홈 집/외출 저장 | 사용 중 |
| `GET/POST /api/goals` | 목표 목록/등록 | 사용 중 |
| `PATCH /api/goals/{id}?user_id=...` | 목표 주기·시각·전달 설정 | 사용 중 |
| `GET /api/goals/{id}/checkins?user_id=...` | 진행/오늘 쉼 이력 | 사용 중 |
| `POST /api/goals/{id}/checkins` | 진행/오늘 쉼 기록 (body의 user_id) | 사용 중 |
| `GET /api/today` | 홈, 날짜 요약, 인사이트 | 사용 중 |
| `GET /api/events` | 월간/일간 일정 | 사용 중 |
| `POST /api/events` | 일정 입력 | 사용 중 |
| `PATCH /api/events/{id}?user_id=...` | 일정 수정 | 사용 중 |
| `DELETE /api/events/{id}?user_id=...` | 일정 삭제 | 사용 중 |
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
     body: user_text, user_id, session_id, request_id
  → 서버가 SSE로 `data: {"delta":"..."}` 전송
  → iOS가 delta를 누적해 응답 카드 갱신
  → 완료 후 /server/chat/history 재조회
```

- `sessionId`는 `AriaViewModel` 생성 시 UUID로 만들고 해당 앱 실행 중 문맥 연결에 쓴다.
- 클라이언트는 서버에 과거 history를 직접 보내지 않는다. 서버가 DB에서 최근 이력을 읽는다.
- 서버가 응답에 `client_action`을 포함해도 iOS SSE 파서는 `delta`만 읽으므로 모바일 딥링크/URL 액션은 실행하지 않는다.
- 서버는 룰/로컬 언어 처리와 로컬 모델을 사용한다. 현재 운영의 무료 전용 정책은 유료 AI와 클라우드 fallback을 차단한다.
- `AssistantStreamDecoder`는 SSE 형식, 오류, `[DONE]`을 확인한다. 완료 표식 없이 연결이 끝나면 실패로 처리하며 입력을 보존한다.
- 대화는 기존 서버 영수증, 캡처와 일정 생성은 `apps/server/request_receipts.py`를 통해 요청 번호별 완료 결과를 보존한다. 같은 번호의 재시도는 완료 결과를 반환하며 불확실하거나 내용이 바뀐 요청을 다시 실행하지 않는다.
- 청크 경계에 걸친 `MEMORY`/`SAVE` HTML 마커도 SSE로 노출되지 않도록 서버가 필터링한다.

## 7. 네트워크와 보안 상태

- 개발 편의를 위해 로컬 HTTP 통신을 허용한다.
- 외부 접속용 Cloudflare Access 서비스 토큰 헤더가 구현됐다. `aria.hoseop.dev`는 전체 경로의 Access `Service Auth` 정책과 Tunnel JWT 검증으로 보호한다. 앱 자체 사용자 로그인과 TLS 고정은 없다.
- `userId`는 인증된 계정이 아니라 사용자가 설정에서 입력하는 단순 데이터 분리 키다.
- 기본 HTTPS URL은 집과 외부에서 함께 사용한다. 기존 설치에 다른 주소가 저장돼 있으면 설정을 바꿔야 한다. `localhost`는 실기기 자신을 뜻한다.
- `[String: Any]` 중심 응답 파싱은 여전히 계약 변경을 컴파일 시점에 잡지 못한다.
- URL과 query는 공통 `URLComponents` 경로를 사용하며 서버 오류 `detail`을 사용자 메시지로 전달한다.
- 운영 또는 외부망 연결은 `docs/HOME_MOBILE_SYNC_KO.md`를 따른다. 연결 키는 HTTPS origin에만 전송하고 서버/클라이언트는 개인 응답을 캐시하지 않는다.
- `AriaAPI`는 생성 시 서버/사용자를 캡처한다. 전송 중 설정 변경은 이전 요청을 취소하고 이전 서버 응답이 새 화면을 덮지 않도록 범위를 확인한다. 할 일 완료/삭제도 같은 사용자 ID를 명시한다.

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
3. 할 일/알람 생성·수정·삭제 UI 확대 (일정 CRUD는 구현됨).
4. 실제 모바일 데이터 전환과 최신 내 사이트 화면의 실기기 업데이트 검증 (기존 앱의 서명·설치·연결은 2026-10-18 확인됨).

### P2 — 정확도와 UX 개선

1. 할 일/알람 상세 및 CRUD UI 확대.
2. 날짜 계산과 ViewModel request cancellation 테스트 확대(런타임 취소 로직은 적용됨).
3. 처리 대기 입력은 명시적 재시도를 유지한다. 불확실한 쓰기를 자동 반복하거나 24시간 영수증 만료 후 재전송하는 변경은 피한다.

## 10. 테스트와 검증

- 2026-10-18 커밋 정리: 별도 소스 폴더의 최신 앱으로 Swift 단위 테스트 17개와 UI 3개(사이트 요약·상세·오프라인, 탭 이동 후 월 유지, 목표 탭)를 통과했다. 새 Python 가상환경의 전체 323개 테스트는 322개 통과, MLX 선택 검사 1개 건너뜀이었다. 검증 범위와 재현 명령은 `docs/evaluation/2026-10-18-repository-validation.json`에 있다.
- 2026-10-05: Swift 15개와 UI 5개가 통과했다. SSE 중단/형식 오류, 대기 입력 재실행·서버/사용자 분리, 연결 파일 검증, 실제 URLSession 요청의 사용자/요청 번호/경로 인코딩, 시뮬레이터 Keychain 저장·조회·삭제를 검증했다. UI는 일정 CRUD, 탭 이동 후 월 유지, 오프라인 입력 후 앱 재실행, 목표 탭과 집/외출·목표 기록을 포함한다.
- 서버 39개가 임시 DB에서 통과했다. 일정/캡처 재시도 중복 방지, 내용 충돌, 동시 재시도, 불확실한 결과의 재실행 차단을 포함한다. 운영 DB에 시험 일정을 넣지 않았다.
- 2026-10-05에는 실제 iPhone 대상 `generic/platform=iOS` 무서명 빌드까지 검증했다. 당시 기록은 `docs/evaluation/2026-10-05-ios-stability.json`에 있다. 2026-10-18 Personal Team 서명·설치와 사용자의 실제 실행·연결 확인을 완료했다. 이후 추가한 내 사이트 화면의 실기기 업데이트는 아직 완료하지 않았다.
- `AiraHomeAITests.swift`에 서버 URL 정규화/검증과 localhost 테스트가 있다.
- 오늘 상태 typed DTO 디코딩과 체중/수면 표시 포맷 Swift 테스트가 있다.
- `tests/test_mobile_health_contract.py`가 몸무게·체감 컨디션·취침/기상 API의 저장 계약과 범위 검증을 확인한다.
- `tests/test_ios_server_contract.py`가 기억 id 계약, SSE fast path, 숨김 마커 필터와 단일 OpenAI 호출을 검증한다.
- UI 테스트는 목표 탭과 임시 서버(8766)에 대한 일정 생성·수정·삭제를 포함한다. 실제 운영 DB에 UI 테스트 데이터를 쓰지 않는다.
- 2026-10-04: Swift 단위 테스트 10개와 `HomeModeGoalUITests` 1개가 통과했다. 임시 서버(8767)/별도 사용자에서 외출→앱 종료·재실행→귀가, 확인 켜기, 3일→7일 변경, 서버 저장, 오늘 쉼 이력까지 실제 버튼 조작으로 검증했다. iPhone 18 Pro 시뮬레이터와 전역 설정을 바꾸지 않은 Xcode 경로를 사용했다.
- `tests/test_home_mode_goal_checkins.py` 20개가 모드 영속성, 사용자 분리, 기존 스키마 마이그레이션, 주기 재계산, 외출·야간·연속 음성 차단, 재생 중 중단, 실패 시 미전달 상태 보존, 진행 보고를 검증한다.
- 2026-10-01 후속 검증: Swift 단위 테스트 7개와 UI 테스트 2개 통과. `tests/test_mobile_voice_sync.py`의 5개 테스트로 모바일 CRUD → 다음 날 음성 브리핑과 PC 음성 등록 → 모바일 조회를 확인했다. 날짜 변환, 사용자 분리, 실패 시 원본 보존도 검증한다.
- 2026-10-01 macOS / Xcode 27.0 / iOS 27.0 iPhone 17 시뮬레이터에서 `BUILD SUCCEEDED`, Swift 단위 테스트 5개와 목표 탭 UI 테스트 1개의 `TEST SUCCEEDED`를 확인했다. 앱을 별도로 설치·실행해 홈의 `서버 연결됨` 상태와 실제 `/api/today`, 대화 데이터 표시도 확인했다.
- 명령줄 기본 developer directory는 CommandLineTools였으므로 이번 검증 명령에는 `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer`를 지정했다. 전역 설정은 변경하지 않았다.
- 실제 iPhone의 기존 앱 서명·설치·연결은 확인했다. 내 사이트 추가 버전의 실기기 업데이트, 모바일 데이터 전환, APNs/FCM은 아직 검증하지 않았다. 자세한 실기기 순서는 `docs/IOS_INSTALL_KO.md`를 따른다.

```text
1. Xcode에서 AiraHomeAI.xcodeproj 열기
2. 서명 Team과 capability 확인
3. iOS 17+ 실제 iPhone을 선택해 빌드/실행
4. 설정에서 연결 파일 가져오기 후 /health 테스트
5. 홈 → 대화 → 캡처 → 흐름 → 오늘 → 인사이트 → 기억 순서로 점검
6. Wi-Fi를 끄고 모바일 데이터로 조회·저장 확인
```

## 11. 파일 책임 지도

| 파일 | 책임 |
|---|---|
| `AiraHomeAIApp.swift` | 앱 진입, AppDelegate, 알림 delegate |
| `ContentView.swift` | 루트 탭, 공유 `AriaViewModel`, 캡처 시트 |
| `AppSettings.swift` | 서버 URL/userId 저장 및 정규화 |
| `AriaAPI.swift` | 전체 HTTP/SSE 클라이언트 |
| `AssistantStreamDecoder.swift` | SSE 데이터/오류/완료 표식 검증 |
| `PendingInputStore.swift` | 서버/사용자별 대기 입력과 초안 영속화 |
| `EventEditorView.swift` | 일정 입력·수정·삭제, 한국 시간 변환 |
| `ServerAccessStore.swift` | HTTPS origin별 Access 키의 Keychain 보관, 인증 헤더, 리다이렉트 차단 |
| `AriaViewModel.swift` | 홈/대화/캡처, 일간/월간, 인사이트 ViewModel |
| `PersonalStatusViewModel.swift` | 오늘 건강 상태 조회, 물·몸무게·컨디션·수면 mutation |
| `HomeView.swift` | 홈 대시보드와 텍스트 composer |
| `HomeModeView.swift` | 서버에 저장하는 집/외출 모드와 실제 저장 결과 표시 |
| `ScheduleView.swift` | 월간 달력과 선택일 아젠다 |
| `DayView.swift` | 오늘 세로 타임라인 |
| `InsightView.swift` | 7일 인사이트 시각화와 응답 파싱 |
| `GoalsView.swift` | 목표 목록/진행률/상기 동의/완료 관리 |
| `SitesView.swift` | 내 사이트 목록/상세, 사이트 DTO와 ViewModel, 수집 상태/행사/소식 표시 |
| `GoalDetailSheet.swift` | 확인 주기·한국 시각·전달 방식 편집, 오늘 진행/쉼 이력 |
| `CaptureView.swift` | 빠른 입력과 영속 대기 목록, 명시적 재시도 |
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
