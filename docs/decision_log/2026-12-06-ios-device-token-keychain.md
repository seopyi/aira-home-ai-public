# 아이폰 기기 토큰은 키체인(AfterFirstUnlockThisDeviceOnly)에 서버 origin별로 둔다

- 날짜: 2026-12-06
- 상태: accepted
- 관련 코드/커밋: PR #8 · `DeviceTokenStore.swift`, `AriaAPI.swift`

C안([기기별 토큰 + 범위](2026-12-05-device-scoped-auth.md))의 2단계. 1단계 서버([토큰 해시 저장·초대 코드](2026-12-05-device-token-storage-and-invites.md))가 주는 `aria_dev_` 토큰을 아이폰 앱이 받아 보관하고 모든 요청에 붙이면서 정한 것들이다.

## Problem

- 서버는 등록 때 토큰을 **한 번만** 돌려준다. 앱이 잃어버리면 다시 초대 코드를 받아야 하고, 새면 그 기기의 신분이 넘어간다.
- 앱에는 이미 Cloudflare Access 키(`CF-Access-Client-Id/Secret`)가 있다. 둘의 역할을 섞지 않아야 한다.
- 앱은 잠금 화면 상태에서도 백그라운드로 알림·리마인더를 새로고침한다(`MobileReminders`). 이때도 토큰이 필요하다(enforce 이후).
- 서버 주소를 바꿀 수 있다(집 LAN IP, 시뮬레이터 localhost, `https://aria.hoseop.dev`). A 서버의 토큰이 B 서버로 가면 안 된다.

## Alternatives

### 저장 위치
| 선택지 | 장점 | 단점 |
|---|---|---|
| UserDefaults | 가장 쉬움 | 평문 plist, 백업에 그대로 포함. **금지** |
| 키체인 (선택) | OS가 암호화, 접근 등급 지정 가능 | API가 장황함(이미 `ServerAccessStore`에 같은 패턴이 있어 재사용) |
| 파일 + Data Protection | 등급 지정 가능 | 키체인보다 실수하기 쉽고 백업 제외를 따로 챙겨야 함 |

### 키체인 접근 등급 (`kSecAttrAccessible`)
| 등급 | 잠금 중 읽기 | 백업/새 기기 이전 | 판단 |
|---|---|---|---|
| `WhenUnlockedThisDeviceOnly` | ✗ | ✗ | Cloudflare 키가 쓰는 등급. 잠금 중 백그라운드 새로고침이 토큰 없이 나가 enforce 후 401 |
| `AfterFirstUnlockThisDeviceOnly` (선택) | 재부팅 후 첫 잠금 해제 이후 ✓ | ✗ | 백그라운드 작업과 맞고, 다른 기기로 복사되지 않음 |
| `AfterFirstUnlock` | ✓ | ✓ (암호화 백업) | 백업에서 복원한 **다른 아이폰**이 같은 토큰을 쓰게 됨 → "기기별 토큰"의 의미가 깨짐 |
| `WhenPasscodeSetThisDeviceOnly` | ✗ | ✗ | 암호를 끄면 항목이 지워짐. 너무 엄격 |

### 어떤 요청에 붙일까
- 모든 요청에 무조건 → 서버 주소를 바꾸면 이전 서버의 토큰이 새 서버로 간다.
- **토큰을 받은 origin(`scheme://host:port`)과 같은 요청에만** (선택) → Cloudflare 키(`ServerAccessCredentials.authorize`)와 같은 규칙.

## Decision

- `DeviceTokenStore`: 키체인 generic password, service `ai.aria.device-token`, account = 서버 origin. 값은 `{origin, token, deviceId, userId, deviceName, expiresAt}` JSON.
- 접근 등급 `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`.
- 헤더: `AriaAPI.makeRequest` 한 곳(모든 요청이 지나는 곳)에서 Cloudflare 키 다음에 `Authorization: Bearer <토큰>`. 토큰이 없으면 헤더도 없다(기록 모드에서 `missing_token`으로 남음).
  - Cloudflare 키 = 문 앞(Access)을 지나갈 자격, 기기 토큰 = 누구의 어떤 기기인가. 둘 다 보낸다.
- 등록: 설정 > 기기 인증에서 초대 코드 + 기기 이름(기본 `iPhone (iPhone17,1)` 같은 모델명) → `POST /api/auth/register`. 400이면 서버 `detail` 문장을 그대로 보여 준다.
- 해제: `DELETE /api/auth/devices/current` → 성공 또는 **401(이미 폐기·만료)** 이면 키체인 삭제. 연결 실패·500이면 토큰을 남기고 오류를 보여 준다(서버에 살아 있는 토큰을 로컬만 지워 "고아 토큰"을 만들지 않기 위해).
- 노출 방지
  - `DeviceCredential`·`DeviceRegistration`은 `description`/`debugDescription`/`customMirror`에서 토큰을 `<redacted>`로 바꾼다 → `print`, `dump`, 디버거 요약, 크래시 리포트의 값 표시에 토큰이 안 나온다.
  - 등록 응답 해석 실패 시 응답 본문을 오류 문장에 넣지 않는다(`AriaError.invalidResponse`).
  - 화면에는 기기 이름과 사용자만 보인다.
- 토큰 모양 검사: `aria_dev_` 접두어, 출력 가능한 ASCII만, 512바이트 이하. 헤더 주입(줄바꿈)과 깨진 응답을 저장 전에 거른다.

## Trade-offs

- `AfterFirstUnlock`은 `WhenUnlocked`보다 열려 있는 시간이 길다. 재부팅 후 첫 잠금 해제 뒤에는 잠금 중에도 앱 프로세스가 읽을 수 있다. 백그라운드 새로고침을 위해 받아들였다.
- `ThisDeviceOnly`라서 새 아이폰으로 옮기면 다시 초대 코드를 받아야 한다. 의도한 동작(기기마다 따로 폐기할 수 있어야 함).
- 요청마다 키체인을 읽는다(Cloudflare 키도 같음). 앱 요청 빈도에서는 문제없지만 나중에 메모리 캐시를 둘 수 있다.

## Remaining Risks

- Cloudflare 키는 아직 `WhenUnlockedThisDeviceOnly`라 잠금 중 외부망 백그라운드 요청은 Cloudflare에서 막힐 수 있다. 같은 등급으로 맞출지는 따로 판단.
- 요청 `user_id`는 아직 설정값을 그대로 보낸다. 토큰 사용자와 다르면 서버가 `user_mismatch`로 기록한다. 지우기·바꾸기는 enforce 단계에서.
- 401 오류 문구가 아직 "외부 연결 키"만 안내한다. enforce 때 토큰 만료·폐기 안내를 나눠야 한다.

## 예상 면접 질문

- Q. 모바일 앱에서 인증 토큰을 UserDefaults가 아니라 키체인에 저장하는 이유와, 키체인 접근 등급(`AfterFirstUnlockThisDeviceOnly` 등)을 어떻게 골랐나요?
- Q. 한 앱이 Cloudflare Access 서비스 토큰과 자체 기기 토큰을 동시에 보내는데, 두 인증의 역할은 어떻게 다르고 왜 둘 다 필요한가요?
- Q. 로그아웃 시 서버 폐기 요청이 401이나 네트워크 오류로 실패하면 로컬 토큰은 어떻게 처리해야 하나요?
