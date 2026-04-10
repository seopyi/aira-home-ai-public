# Desktop Voice Client Strategy

## Why This Document Exists

이 문서는 앞으로 ARIA의 음성 클라이언트를 어떻게 가져갈지 다른 에이전트가 바로 이해할 수 있게 정리한 기준 문서입니다.

특히 아래 질문에 빠르게 답하기 위한 문서입니다.

- Mac mini 24시간 상시 구동을 하려면 어떤 구조가 맞는가
- Windows에서도 같은 음성 클라이언트를 계속 써야 하는가
- macOS용과 Windows용을 따로 만들지, 하나의 공용 앱으로 갈지
- 서버와 음성 클라이언트의 책임을 어디서 나눌지

## Final Direction

ARIA의 방향은 `서버 하나 + 공용 데스크톱 음성 클라이언트 하나 + 모바일 앱` 구조입니다.

즉:

- `apps/server`: Mac mini에서 24시간 도는 중앙 두뇌
- `apps/pc-assistant`: 앞으로는 개념적으로 `desktop voice client`
- `apps/mobile`: 일정/알람/브리핑/대화 결과를 확인하는 모바일 앱

여기서 중요한 점은 `pc-assistant`를 Windows 전용 앱으로 유지하는 것이 아니라,
`macOS와 Windows에서 같이 도는 공용 desktop voice client`로 키우는 것입니다.

## Core Principle

앱은 하나로 유지하고, 운영체제에 따라 달라지는 부분만 얇게 분기합니다.

이 문서에서 말하는 `플랫폼별 얇은 분기`는 다음 뜻입니다.

- 핵심 음성 UX 로직은 하나로 유지
- OS마다 다른 오디오 장치, 비프음, 자동 시작 방식만 따로 처리
- macOS용 앱을 새로 하나 만들고 Windows용 앱을 또 따로 만드는 방향은 피함

정리하면:

- `공용 음성 클라이언트`: 하나
- `OS 의존 레이어`: macOS / Windows별 얇은 adapter

## Why This Is The Right Choice

이 방향이 맞는 이유는 명확합니다.

- Mac mini에서는 24시간 상시 음성 허브처럼 테스트할 수 있어야 함
- Windows PC에서는 다른 장소 테스트나 개발용 클라이언트로 계속 써야 함
- 핵심 음성 UX를 두 코드베이스로 분리하면 유지보수 비용이 급격히 커짐
- 웨이크워드, barge-in, STT/TTS 흐름, 서버 호출은 OS보다 제품 로직이 더 중요함
- 차이는 장치 접근과 운영체제 통합 정도에 그침

## Product Model

### 1. Mac mini role

Mac mini는 최종적으로 두 역할을 같이 가집니다.

- 중앙 서버
- 집에서 24시간 듣고 반응하는 메인 음성 클라이언트

즉 Mac mini는 `server only`를 넘어서,
최종적으로는 `server + home voice endpoint`가 됩니다.

### 2. Windows role

Windows는 계속 필요합니다.

- 개발 환경
- 외부 장소 테스트
- 친구 집/다른 장소에서 임시 음성 클라이언트 테스트
- macOS 환경이 없는 사용자/테스터용 데스크톱 클라이언트

즉 Windows 클라이언트는 버리는 대상이 아니라,
같은 desktop voice client의 다른 실행 환경입니다.

### 3. Mobile role

모바일은 음성 엔진이 아니라 companion client입니다.

- 일정 확인
- AI가 짠 계획 확인
- 알람/브리핑 확인
- 수정/조회/푸시 수신

## Shared Responsibilities In The Desktop Voice Client

아래는 macOS와 Windows에서 최대한 동일하게 유지해야 합니다.

- wake word 흐름
- microphone capture orchestration
- voice activity / barge-in 흐름
- local command capture state machine
- server request/response bridge
- alarm speech UX
- command normalization entry flow
- session and conversation UX
- retry / reconnect behavior

이 로직은 제품 자체의 경험이므로 플랫폼별로 갈라지면 안 됩니다.

## Platform-Specific Thin Adapters

아래는 운영체제별로 분리해도 되는 얇은 레이어입니다.

### macOS-specific

- `say` 기반 로컬 테스트 경로
- CoreAudio 장치 이름 차이
- launchd 등록
- Mac mini 부팅 시 자동 시작
- macOS 권한 이슈(마이크 접근 등)

### Windows-specific

- `winsound` 또는 Windows 비프 처리
- Windows 장치 인덱스/장치명 차이
- 시작 프로그램 등록 방식
- PowerShell / batch 실행 래퍼

### Cross-platform abstraction targets

앞으로는 아래 항목을 별도 adapter 레이어로 분리하는 것이 좋습니다.

- beep / acknowledgement sound
- audio device resolution
- local audio playback backend
- startup/install hooks
- host OS metadata detection

## Server Boundary

서버가 소유해야 하는 것은 계속 더 늘어납니다.

- GPT 호출
- 일정/할일/알람 판단
- relative time parsing
- planning / replan / briefing
- weather / route / home context
- memory / history persistence
- background runtime / proactive scheduler
- backup / maintenance / health endpoints

반대로 desktop voice client에 남길 것은 다음입니다.

- 웨이크워드 감지
- 마이크 입력
- 로컬 음성 재생 제어
- local interruption handling
- 로컬 장치 제어
- 서버 호출 브리지

한 줄로 말하면:

- `brain = server`
- `ears + mouth + device glue = desktop voice client`

## Naming Direction

현재 폴더명은 `apps/pc-assistant`지만,
개념적으로는 이미 `desktop voice client`입니다.

추후 이름 정리는 아래 중 하나로 가는 것이 좋습니다.

- `apps/desktop-voice-client`
- `apps/voice-client`

즉 `pc-assistant`라는 이름 때문에 Windows 전용처럼 보이는 오해를 줄여야 합니다.

## Refactor Direction

### Phase 1. Conceptual cleanup

- `apps/pc-assistant`를 Windows 전용이 아니라 공용 desktop voice client로 정의
- 문서, README, 설명 문구를 그 기준으로 통일
- 서버와 클라이언트 책임을 더 명확히 분리

### Phase 2. Platform adapter split

- 비프음
- 오디오 장치 탐색
- 자동 시작
- OS별 예외 처리

이 부분을 `platform/` 또는 adapter 모듈로 분리합니다.

### Phase 3. Mac mini first-class support

- Mac mini에서 microphone + speaker + wake word + barge-in 실구동
- launchd 또는 안정적인 host process 방식으로 상시 실행
- Docker server와 함께 운영되는 구조 정착

### Phase 4. Windows parity

- 같은 클라이언트 코드가 Windows에서도 동일 UX로 동작하도록 유지
- 장치명/드라이버 차이만 adapter에서 흡수

## Non-Goals

아래 방향은 현재 기준으로 비추천입니다.

- macOS 전용 음성 앱을 새로 따로 만드는 것
- Windows 전용 음성 앱을 별도 코드베이스로 유지하는 것
- 서버와 음성 클라이언트가 모두 GPT/판단 로직을 중복 소유하는 것
- 모바일 앱에 무거운 AI 판단을 다시 넣는 것

## Immediate Working Rule For Future Agents

다른 에이전트는 앞으로 아래 원칙을 기본값으로 사용합니다.

1. `apps/server`는 ARIA의 중앙 두뇌로 계속 강화한다.
2. `apps/pc-assistant`는 사실상 cross-platform desktop voice client로 다룬다.
3. macOS 지원을 위해 새 앱을 만들기보다 기존 client에서 OS 의존 부분만 분리한다.
4. Windows 지원은 유지 대상이며, 개발/휴대 테스트용 클라이언트로 계속 중요하다.
5. 새 기능을 넣을 때 먼저 `server responsibility`인지 `desktop client responsibility`인지부터 판단한다.

## One-Paragraph Summary

ARIA는 `Mac mini server + cross-platform desktop voice client + mobile companion app` 구조로 간다.
음성 클라이언트는 macOS용과 Windows용을 따로 재개발하는 것이 아니라, 하나의 공용 앱을 유지하면서 운영체제에 따라 달라지는 오디오/시작 방식만 얇게 분기한다.
서버는 두뇌를 맡고, 데스크톱 음성 클라이언트는 듣고 말하고 장치와 붙는 역할을 맡는다.
