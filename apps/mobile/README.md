# Mobile App

이 폴더는 ARIA Home AI의 모바일 클라이언트 영역입니다.

## Goal

- AI가 생성한 일정과 할 일 확인
- 알람, 브리핑, 추천 스케줄 확인
- 일정 추가/수정/삭제
- 명시적으로 등록한 목표의 진행률·상기·일시중지·완료 관리
- 푸시 알림 수신
- 대화 기반 계획 결과를 모바일에서 소비

## Current Layout

- `src`: 공용 영역을 위한 자리(현재 핵심 앱 로직은 플랫폼별 코드에 있음)
- `android`: Jetpack Compose 기반 Android 클라이언트
- `ios`: SwiftUI 기반 iOS 클라이언트

현재 iOS 구현을 빠르게 파악하려면 `../../docs/IOS_CURRENT_STATE_KO.md`를 먼저 읽습니다.
