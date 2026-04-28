# Android App Issue Report

작성일: 2026-04-17

## 문제 요약

안드로이드 앱의 주요 화면에서 한국어 UI 문구가 깨져 보이는 문제가 있었습니다.
앱은 컴파일 자체는 되었지만, 하단 탭 이름과 홈/오늘/인사이트/설정 화면의 안내 문구가 읽기 어려운 상태였습니다.

## 원인

- 일부 Android Kotlin 파일과 모바일 테스트 문서가 잘못된 문자 인코딩 상태로 저장되면서 한국어 문자열이 손상되었습니다.
- 이 문제는 코드 문법 오류로 이어지지 않아 빌드 단계에서는 바로 드러나지 않았습니다.
- 대신 런타임 UI와 문서에서만 문자열 깨짐 현상으로 나타났습니다.

## 수정 내용

- 하단 네비게이션 라벨을 정상 한국어로 복구했습니다.
- 홈 화면, 대화 화면, 오늘 화면, 인사이트 화면, 설정 화면의 사용자 문구를 정리했습니다.
- `AriaViewModel`의 상태 메시지와 응답 카드 제목/보조 문구를 정상 한국어로 복구했습니다.
- `docs/MOBILE_FASTAPI_TESTING.md` 문서의 깨진 내용을 읽을 수 있는 형태로 다시 작성했습니다.

## 수정한 파일

- `apps/mobile/android/app/src/main/java/ai/aria/mobile/ui/AriaApp.kt`
- `apps/mobile/android/app/src/main/java/ai/aria/mobile/ui/screens/HomeScreen.kt`
- `apps/mobile/android/app/src/main/java/ai/aria/mobile/ui/screens/ConversationsScreen.kt`
- `apps/mobile/android/app/src/main/java/ai/aria/mobile/ui/screens/DayScreen.kt`
- `apps/mobile/android/app/src/main/java/ai/aria/mobile/ui/screens/InsightScreen.kt`
- `apps/mobile/android/app/src/main/java/ai/aria/mobile/ui/screens/SettingsScreen.kt`
- `apps/mobile/android/app/src/main/java/ai/aria/mobile/ui/viewmodel/AriaViewModel.kt`
- `docs/MOBILE_FASTAPI_TESTING.md`

## 검증 결과

아래 명령으로 수정 후 빌드와 테스트를 다시 확인했습니다.

```powershell
Set-Location apps/mobile/android
.\gradlew.bat :app:compileDebugKotlin
.\gradlew.bat :app:assembleDebug
.\gradlew.bat :app:testDebugUnitTest
```

결과:

- `:app:compileDebugKotlin` 성공
- `:app:assembleDebug` 성공
- `:app:testDebugUnitTest` 성공

## 참고

이번 문제는 기능 로직보다 문자열 자산 손상에 가까운 문제였습니다.
비슷한 현상이 다시 보이면, 최근 수정된 Kotlin/Markdown 파일의 저장 인코딩이 UTF-8인지 우선 확인하는 것이 좋습니다.
