# ARIA iOS

SwiftUI 기반 iOS 클라이언트다. 현재 구조, 화면별 기능, 서버 API 연결, 알려진 미완성 항목은 다음 문서를 먼저 본다.

- `../../../docs/IOS_CURRENT_STATE_KO.md`

Xcode 프로젝트: `AiraHomeAI/AiraHomeAI.xcodeproj`

## 현재 핵심 흐름

- 홈: 오늘 일정과 서버 연결 상태, 컨디션·물·몸무게·최근 수면 요약
- 인사이트: 물·몸무게·체감 컨디션·취침/기상 직접 기록 + 7일 패턴
- 캘린더: 월간 일정과 선택 날짜 아젠다, 자연어 빠른 일정 추가
- 메모리: ARIA가 기억한 사용자 정보 조회·삭제

일상 상태 기록은 서버의 로컬 DB에 저장되며 OpenAI 토큰을 사용하지 않는다.

## 원격 푸시 실기기 설정

앱 코드는 Firebase가 없을 때도 빌드되며 알림 권한/로컬 표시만 동작한다. FCM 원격 푸시를 켜려면 Xcode에서 다음 외부 설정이 필요하다.

1. `https://github.com/firebase/firebase-ios-sdk` 패키지의 `FirebaseCore`, `FirebaseMessaging` 제품 추가
2. Firebase Console에서 받은 `GoogleService-Info.plist`를 앱 타깃에 추가
3. 앱 타깃의 Push Notifications 및 Background Modes > Remote notifications capability 활성화
4. 유료 Apple Developer Team으로 실제 iPhone에서 토큰 등록과 테스트 푸시 확인
