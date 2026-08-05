# ARIA iOS

SwiftUI 기반 iOS 클라이언트다. 현재 구조, 화면별 기능, 서버 API 연결, 알려진 미완성 항목은 다음 문서를 먼저 본다.

- `../../../docs/IOS_CURRENT_STATE_KO.md`

Xcode 프로젝트: `AiraHomeAI/AiraHomeAI.xcodeproj`

## 원격 푸시 실기기 설정

앱 코드는 Firebase가 없을 때도 빌드되며 알림 권한/로컬 표시만 동작한다. FCM 원격 푸시를 켜려면 Xcode에서 다음 외부 설정이 필요하다.

1. `https://github.com/firebase/firebase-ios-sdk` 패키지의 `FirebaseCore`, `FirebaseMessaging` 제품 추가
2. Firebase Console에서 받은 `GoogleService-Info.plist`를 앱 타깃에 추가
3. 앱 타깃의 Push Notifications 및 Background Modes > Remote notifications capability 활성화
4. 유료 Apple Developer Team으로 실제 iPhone에서 토큰 등록과 테스트 푸시 확인

