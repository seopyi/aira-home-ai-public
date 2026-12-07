# 구글·카카오 로그인 설정 (사용자가 직접 할 일)

ARIA 서버와 아이폰 앱에는 구글·카카오 로그인 코드가 들어 있다. 실제로 쓰려면 **각 공급자 콘솔에 앱을 만들고**, 받은 값을
**서버 `.env`**와 **Xcode 빌드 설정**에 넣어야 한다. 아래 값은 모두 **예시**다. 실제 값은 Git에 올리지 않는다.

설계 이유: [decision_log/2026-12-07-social-login.md](../decision_log/2026-12-07-social-login.md) · 개념: [study/OIDC_SOCIAL_LOGIN_CONCEPTS.md](../study/OIDC_SOCIAL_LOGIN_CONCEPTS.md)

> 하나만 설정해도 된다. 클라이언트 ID/앱 키를 넣지 않은 공급자는 앱에 버튼이 보이지 않는다.

앱 번들 ID는 Xcode → AiraHomeAI 타깃 → Signing & Capabilities의 Bundle Identifier다. 아래에서 `com.example.AiraHomeAI`로 적었다.

## 1. Google Cloud — iOS OAuth 클라이언트

1. [Google Cloud Console](https://console.cloud.google.com/) → 프로젝트 만들기(또는 고르기).
2. **API 및 서비스 → OAuth 동의 화면**: 사용자 유형 "외부", 앱 이름·지원 이메일 입력. 범위는 `openid`, `email`, `profile`만.
   - 게시 상태가 "테스트"면 **테스트 사용자**에 추가한 구글 계정만 로그인된다. 나와 친구 계정을 넣는다.
3. **사용자 인증 정보 → 사용자 인증 정보 만들기 → OAuth 클라이언트 ID**
   - 애플리케이션 유형: **iOS**
   - 번들 ID: `com.example.AiraHomeAI`
4. 만들어진 값 두 개를 적어 둔다.
   - 클라이언트 ID: `123456789012-abcdefg.apps.googleusercontent.com`
   - iOS URL 스킴(역순 클라이언트 ID): `com.googleusercontent.apps.123456789012-abcdefg`
   - iOS 클라이언트에는 클라이언트 보안 비밀(secret)이 없다. 그게 맞다.

## 2. Kakao Developers — 앱 만들기

1. [Kakao Developers](https://developers.kakao.com/) → 내 애플리케이션 → 애플리케이션 추가.
2. **앱 키**에서 **네이티브 앱 키**를 적어 둔다: `0123456789abcdef0123456789abcdef` (REST API 키·JavaScript 키·Admin 키가 아니다)
3. **플랫폼 → iOS 플랫폼 등록**: 번들 ID `com.example.AiraHomeAI`.
4. **카카오 로그인 → 활성화 설정**: ON.
5. **카카오 로그인 → OpenID Connect 활성화 설정**: **ON**. 이게 꺼져 있으면 ID 토큰이 오지 않아 서버가 로그인을 확인할 수 없다.
6. **동의항목**: 닉네임 정도면 된다. 서버는 이메일을 쓰지 않는다(`sub`만 쓴다).
7. **보안 → Client Secret**: 쓰지 않는다(앱에 비밀값을 넣을 수 없다).

## 3. 서버 `.env` (맥미니)

```dotenv
# 공급자: 비우면 그 버튼이 앱에 안 보인다. 쉼표로 여러 개 가능.
ARIA_GOOGLE_CLIENT_IDS=123456789012-abcdefg.apps.googleusercontent.com
ARIA_KAKAO_APP_KEYS=0123456789abcdef0123456789abcdef

# 주인: 처음 로그인할 때 이 계정을 기존 사용자(default) + 관리자에 묶는다.
# 구글: 구글이 확인한 이메일이면 된다.
ARIA_OWNER_EMAILS=me@example.com
# 카카오(이메일 확인 값이 없어서 sub로 지정): 아래 4-2 참고. 모르면 비워 둔다.
ARIA_OWNER_IDENTITIES=
# 주인 사용자 ID. 기본 default (아이폰 설정 화면의 사용자 ID와 같게)
ARIA_OWNER_USER_ID=default
```

- 클라이언트 ID·앱 키는 비밀값은 아니지만(앱에도 들어감) `.env`는 Git에 올리지 않는다.
- 서버를 다시 시작해야 적용된다. 확인:

```bash
curl -s http://127.0.0.1:8000/api/auth/providers
```

`{"providers":[{"id":"google",...},{"id":"kakao",...}],"invite_code":true}`처럼 넣은 공급자만 보이면 된다.

## 4. 처음 로그인

### 4-1. 주인 (구글)
앱 설정 → 기기 인증 → "구글로 로그인". `ARIA_OWNER_EMAILS`의 계정이면 바로 `default` + 관리자 기기가 된다.
예전처럼 관리자 승격 curl(`AUTH_CUTOVER_KO.md` 4-1)은 필요 없다.

### 4-2. 주인 (카카오도 쓰고 싶을 때)
- 쉬운 길: 구글로 로그인한 아이폰에서 "카카오 계정 연결"을 누른다. 같은 사용자·관리자로 연결된다.
- 카카오만 쓸 때: 카카오로 한 번 로그인하면 "초대 코드가 필요해요"로 거절되고, 서버 로그에
  `auth login refused: signup_requires_invite provider=kakao sub=1234567890`이 남는다. 그 값을
  `ARIA_OWNER_IDENTITIES=kakao:1234567890`으로 넣고 서버를 다시 시작한 뒤 다시 로그인한다.

### 4-3. 친구
아직은 맥미니에서 초대 코드를 만든다 ([AUTH_CUTOVER_KO.md](AUTH_CUTOVER_KO.md) 1절, `user_id`는 친구용 새 ID).
친구는 앱에서 "초대 코드가 있어요"에 코드를 넣은 뒤 구글/카카오로 로그인한다. 한 번 연결되면 다음부터는 로그인만 하면 된다.

### 4-4. 막기
```bash
curl -s http://127.0.0.1:8000/server/admin/auth/identities
curl -s -X DELETE http://127.0.0.1:8000/server/admin/auth/identities/<신원 ID>
```
신원을 막아도 이미 받은 기기 토큰은 남는다. `/server/admin/auth/devices`에서 그 사용자의 기기도 폐기한다.

## 5. Xcode (아이폰 앱)

아이폰 앱 쪽 설정은 아이폰 PR에서 확정한다. 계획은 다음과 같다.

| 공급자 | 앱이 쓰는 방식 | Xcode에 넣을 것 |
|---|---|---|
| 구글 | `ASWebAuthenticationSession` + PKCE (SDK 없음) | **없음.** 클라이언트 ID는 서버의 `/api/auth/providers`에서 받고, 콜백 스킴(`com.googleusercontent.apps.…`)은 `ASWebAuthenticationSession`이 직접 받아서 Info.plist 등록이 필요 없다 |
| 카카오 | KakaoSDK (카카오톡 앱으로 로그인) | 빌드 설정 `ARIA_KAKAO_NATIVE_APP_KEY` = 네이티브 앱 키. Info.plist의 URL 스킴 `kakao$(ARIA_KAKAO_NATIVE_APP_KEY)`와 SDK 초기화가 이 값을 쓴다 |

## 6. 확인하지 못한 것

- 실제 구글·카카오 키로 로그인해 보지 않았다(콘솔 앱이 아직 없다). 처음 해 볼 때 서버 로그의 `auth login refused: id_token_invalid ... reason=`을 보면 무엇이 틀렸는지 알 수 있다.
  - `bad_audience`: `.env`의 클라이언트 ID/앱 키가 앱이 쓴 값과 다르다(카카오는 **네이티브 앱 키**).
  - `bad_nonce`: 앱이 서버 nonce를 공급자에 넘기지 못했다.
  - `jwks_unavailable`: 맥미니에서 `googleapis.com`/`kauth.kakao.com`에 나가지 못한다.
