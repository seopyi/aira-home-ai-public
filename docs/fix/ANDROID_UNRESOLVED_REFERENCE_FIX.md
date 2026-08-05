# Android 'Unresolved reference' 오류 — 원인 및 해결

발생 파일: `AppContainer.kt`

---

## 오류 목록

```
Unresolved reference 'BuildConfig'
Unresolved reference 'squareup'
Unresolved reference 'okhttp3'
Unresolved reference 'retrofit2'
Unresolved reference 'HttpLoggingInterceptor'
Cannot infer type for this parameter. Specify it explicitly.
```

---

## 원인

### 코드나 설정 문제가 아니다

`build.gradle.kts` 와 `libs.versions.toml` 을 확인한 결과, 의존성은 **올바르게 선언되어 있다.**

```toml
# libs.versions.toml — 이미 다 있음
retrofit = { group = "com.squareup.retrofit2", name = "retrofit", version.ref = "retrofit" }
okhttp-logging-interceptor = { group = "com.squareup.okhttp3", name = "logging-interceptor", version.ref = "okhttp" }
moshi-kotlin = { group = "com.squareup.moshi", name = "moshi-kotlin", version.ref = "moshi" }
```

```kotlin
// build.gradle.kts — 이미 다 있음
implementation(libs.retrofit)
implementation(libs.retrofit.converter.moshi)
implementation(libs.moshi.kotlin)
implementation(libs.okhttp.logging.interceptor)
buildFeatures { buildConfig = true }  // BuildConfig 생성 활성화
```

### 실제 원인: Gradle Sync 미실행 또는 IDE 캐시 오염

Android Studio는 `libs.versions.toml` 이 바뀌거나 `.gradle` 캐시가 오래되면
**Gradle Sync 를 다시 실행하기 전까지 라이브러리를 인식하지 못한다.**

`BuildConfig` 는 Gradle 빌드 시 자동 생성되는 클래스인데,
빌드가 한 번도 안 돌았거나 캐시가 꼬이면 IDE 에서 "없는 클래스" 로 표시된다.

---

## 해결 순서

### 1단계 — Gradle Sync (가장 먼저)

```
Android Studio 메뉴:
File → Sync Project with Gradle Files

또는 상단 툴바의 코끼리 아이콘(🐘) 클릭
```

Sync 완료 후 오류가 사라지면 끝.

---

### 2단계 — 그래도 남아있으면: Clean + Rebuild

```
Build → Clean Project
Build → Rebuild Project
```

`BuildConfig` 관련 오류는 이 단계에서 대부분 해결된다.

---

### 3단계 — 그래도 남아있으면: 캐시 초기화

```
File → Invalidate Caches...
→ "Invalidate and Restart" 클릭
```

Android Studio 재시작 후 Gradle Sync 한 번 더 실행.

---

### 4단계 — 그래도 안 되면: .gradle 폴더 수동 삭제

터미널에서:

```bash
# 프로젝트 루트 (apps/mobile/android)
cd apps/mobile/android
rm -rf .gradle
rm -rf app/build
```

삭제 후 Android Studio 에서 Gradle Sync 실행.

---

## 왜 이런 일이 생기나 (원리)

```
libs.versions.toml 수정
        │
        ▼
Gradle이 아직 새 toml을 처리 안 함
        │
        ▼
IDE의 인덱스에는 이전 상태 남아있음
        │
        ▼
"squareup", "retrofit2" 등 패키지를 모름 → Unresolved reference

BuildConfig는 별도로:
        │
        ▼
build.gradle.kts에 buildConfig = true 선언 있어도
실제 BuildConfig.java는 첫 빌드 시 app/build/generated/... 에 생성됨
빌드 전에는 IDE가 클래스를 찾지 못함 → Unresolved reference 'BuildConfig'
```

---

## 요약

| 오류 | 원인 | 해결 |
|------|------|------|
| `squareup`, `okhttp3`, `retrofit2` | Gradle Sync 미실행 | File → Sync Project with Gradle Files |
| `BuildConfig` | 빌드 전 미생성 클래스 | Build → Rebuild Project |
| `Cannot infer type` | 위 오류의 연쇄 반응 | 위 두 개 해결하면 자동 해결 |

**코드 수정 필요 없음. Sync → Rebuild 순서로 실행하면 된다.**
