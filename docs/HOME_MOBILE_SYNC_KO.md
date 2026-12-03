# 집 음성 비서와 iPhone 텍스트 앱 사용

기준일: 2026-10-05.

## 사용 방식

- 집 PC: `아리아` 호출, 음성 입력, 음성 브리핑.
- iPhone: 텍스트 입력, 일정 생성·수정·삭제, 기록 조회. 앱에 음성 기능을 추가하지 않는다.
- 집의 중앙 서버: 양쪽의 요청을 처리하고 같은 DB에 저장한다.

집에서 음성으로 등록한 일정은 앱의 캘린더에 보인다. 밖에서 앱으로 등록하거나 바꾼 일정은 집에서 `내일 일정 브리핑해줘`라고 할 때 최신 내용으로 읽는다. PC 주인 화자와 앱의 기본 데이터 사용자 ID는 `default`다.

## 앱 사용

캘린더에서 날짜를 선택하고 `일정 추가`를 누른다. 제목, 시작/종료 시간, 장소, 메모를 입력해 저장한다. 기존 일정 행을 누르면 수정과 삭제가 가능하다. 서버 오류가 나면 입력 내용을 유지하고 실패를 안내한다.

홈·캘린더·타임라인은 앱이 활성화된 동안 2초마다 다시 읽고, 앱을 다시 열 때도 갱신한다. 이 주기와 네트워크 응답 시간만큼 화면 반영이 지연될 수 있다. 앱을 닫아둔 상태에서 화면을 갱신하거나 음성을 처리하는 기능은 사용하지 않는다. 음성 브리핑은 서버 DB를 직접 읽으므로 앱을 열어두지 않아도 최신 기록을 사용한다.

## Mac 상시 실행

이 Mac에는 `ai.aria.home` 로그인 자동 실행을 설치했다. 서버와 PC 음성 클라이언트를 함께 관리하고 종료 시 재시작한다. `caffeinate`로 실행 중 자동 잠자기를 방지한다. Mac을 재부팅하면 사용자 로그인이 필요하다.

2026-10-01에는 실행 프로세스를 종료한 뒤 새 프로세스로 자동 복구되는 것을 실제 확인했다. 복구 후 중앙 서버 `/health`와 알람 worker/watchdog도 정상 상태였다.

```sh
.venv/bin/python tools/home_service.py status
```

설정 미리 보기, 설치, 중지/자동 실행 해제:

```sh
.venv/bin/python tools/home_service.py plan --tunnel-token-file "$HOME/.config/aria/tunnel-token"
.venv/bin/python tools/home_service.py install --tunnel-token-file "$HOME/.config/aria/tunnel-token"
.venv/bin/python tools/home_service.py remove
```

현재처럼 상시 실행이 활성화되어 있으면 별도 `run-local.sh`를 함께 실행해 음성 클라이언트를 중복으로 만들지 않는다. 로그는 `~/Library/Logs/ARIA/home.log`, `home-error.log`에 있다. DB와 음성 프로필은 기존 경로를 계속 사용한다.

## Cloudflare 외부 연결

구성은 `iPhone → HTTPS 도메인 → Cloudflare Access → Tunnel → 집의 중앙 서버`다. DB는 집에 남는다. Tunnel은 집에서 Cloudflare에 연결하므로 공유기 포트포워딩은 필요 없다. [Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/).

도메인은 `hoseop.dev`, 아리아의 외부 주소는 `https://aria.hoseop.dev`다. 2026-10-05 DNS의 `aria` CNAME을 Tunnel로 연결하고 실제 HTTPS 응답을 검증했다. 이 Mac에는 Cloudflare 공식 릴리스의 `cloudflared 2026.9.3`을 체크섬 검증 후 `~/.local/bin/cloudflared`에 설치했다.

Cloudflare Access의 `ARIA Home` 앱은 `aria.hoseop.dev` 전체 호스트를 보호한다. `ARIA iPhone only` 정책의 **Service Auth** 조건으로 `ARIA iPhone` 서비스 토큰을 허용한다. 2026-10-17에는 `ARIA owner web login` **Allow** 정책을 추가해 Cloudflare 관리 계정의 본인 이메일 한 개로 브라우저에서도 로그인할 수 있게 했다. Everyone/Bypass 정책은 없다. OPTIONS 인증 우회와 App Launcher 노출도 껐다. 서비스 키 유효기간은 1년, 만료일은 2027-10-05다.

웹 주소는 `https://aria.hoseop.dev/web`이다. 로그인 화면에서 **Cloudflare**를 선택하고 허용된 본인 계정으로 로그인한다. 인증 없는 웹 요청은 로그인 화면으로 302 이동하며, 로그인 후에는 브라우저 세션으로 API를 호출한다. 애플리케이션 세션은 기존과 같이 24시간이다. 서비스 토큰 방식도 함께 유지한다. 2026-10-17 실제 Chrome 로그인 후 웹 화면의 연결 상태와 일정/할 일 조회를 확인했고, 기존 서비스 키의 `/health`, `/web`, `/api/events`는 200, 외부 관리 문서와 금융 조회는 403인 것을 확인했다. 잘못된 서비스 키도 데이터를 받지 못하고 로그인 화면으로 302 이동한다.

Tunnel `aria-home`의 유일한 공개 경로는 `aria.hoseop.dev → http://127.0.0.1:8000`이다. **Protect with Access**를 켜서 Tunnel에서도 Cloudflare가 서명한 JWT의 팀과 ARIA 앱 AUD를 검증한다. 나머지 호스트는 404이며 private network 라우팅은 껐다. 이 설정은 connector가 받은 실제 구성 로그에서도 확인했다. [원본 서버 인증 검증](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/origin-parameters/).

서버는 Host가 IP 주소·`localhost`이거나 `ARIA_ALLOWED_HOSTS`(쉼표 구분)에 있는 이름일 때만 요청을 받는다. Tunnel은 공개 도메인을 Host로 전달하므로 `.env`에 `ARIA_ALLOWED_HOSTS=aria.hoseop.dev`가 있어야 외부 접속이 동작하며, 없으면 400을 반환한다. 이 Mac의 브라우저가 연 다른 사이트가 DNS를 127.0.0.1로 돌려 개인 데이터를 읽는 것을 막기 위한 검사다. 다른 사이트에서 보낸 POST/PATCH/DELETE도 403으로 거부한다.

서버는 `127.0.0.1:8000`에만 열리고, Uvicorn의 proxy header 신뢰 기능은 껐다. Tunnel과 `--lan`을 함께 켜거나 출처가 불분명한 기존 서버를 재사용하려 하면 실행을 거부한다. `/server/maintenance/*`, `/server/admin/*`, API 문서는 직접 Mac 내부 접속만 허용한다. 금융 API는 별도 금융 인증을 설정하지 않는 한 외부에서 사용할 수 없다. 응답은 `private, no-store`로 캐싱을 막는다.

Tunnel 토큰은 `~/.config/aria/tunnel-token`, iPhone용 키는 `~/.config/aria/iphone-access.json`에 저장했다. 폴더 권한은 0700, 파일 권한은 0600이다. 키를 코드·DB·빌드 산출물에 넣지 않는다. iPhone에 한 번 입력하면 HTTPS origin별 Keychain에 저장되며 다른 서버와 HTTP 주소에는 전송하지 않는다. 리다이렉트도 따라가지 않는다.

2026-10-05 사용자가 Zero Trust Free를 직접 활성화했다. 계정 설정에서 월 $0, 좌석 0/50을 확인했다. 좌석 한도는 일정 개수나 명령 횟수가 아니라 인증한 사용자 수이며, 한도를 채우면 추가 사용자의 로그인을 차단한다. Access Service Token은 좌석을 사용하지 않는다. [좌석 관리](https://developers.cloudflare.com/cloudflare-one/team-and-resources/users/seat-management/).

가입 화면의 무료 한도 초과 자동 청구 동의는 별도 과금 기능에도 주의해야 하는 조건이다. 아리아 연결에는 무료 Tunnel과 Access만 사용한다. 계정의 다른 프로젝트나 기존 상품은 임의로 변경하지 않는다. Cloudflare의 Budget alerts는 통보 기능이며 자동 정지나 지출 상한이 아니다. [예산 알림](https://developers.cloudflare.com/billing/manage/budget-alerts/). 서버의 무료 AI 정책은 `free_only=true`, `paid_ai_allowed=false`, `cloud_fallback=false`다. 이 설정이 계정 전체 상품에 지출 상한을 거는 것은 아니다.

연결 순서:

1. 기존 사이트와 분리된 `aria.보유도메인` 주소를 정한다. 도메인이 Cloudflare DNS에서 활성 상태인지 확인한다.
2. Cloudflare Access에서 이 호스트 전체를 보호하는 self-hosted application을 만든다. 경로를 `/web`에만 한정하지 않는다.
3. ARIA iPhone용 Service Token을 만들고, 해당 토큰을 허용하는 **Service Auth** 정책을 적용한다. 웹 접속에는 별도의 **Allow** 정책으로 본인 이메일 한 개를 지정하고 Cloudflare 계정 로그인을 사용한다. Service Auth 정책을 유지해야 네이티브 앱도 기존 연결 키로 인증할 수 있다. [서비스 토큰 설정](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/).
4. Cloudflare Dashboard의 Networking → Tunnels에서 remotely-managed Tunnel을 만들고, 공개 호스트의 목적지를 `http://127.0.0.1:8000`으로 지정한다. Additional application settings → Access에서 Protect with Access를 켜고 ARIA Access 앱의 팀 이름과 AUD를 넣는다. Access 보호를 적용한 뒤 경로를 게시한다. [Tunnel 설정](https://developers.cloudflare.com/tunnel/get-started/).
5. Tunnel connector 토큰은 Mac 터미널에서 아래 도구에 붙여 넣는다. 입력은 화면에 표시되지 않고, 저장소 밖의 개인 설정 파일에 저장된다. 채팅으로 보낼 필요가 없다.

```sh
.venv/bin/python tools/home_service.py set-tunnel-token
.venv/bin/python tools/home_service.py install --tunnel-token-file "$HOME/.config/aria/tunnel-token"
```

위 설치는 기존 상시 실행을 갱신해 서버·음성·Tunnel을 함께 관리한다. 기본은 서버를 loopback에만 열고, 집 안과 밖의 iPhone은 같은 HTTPS 주소를 사용한다. Tunnel 토큰과 iPhone Access 토큰은 서로 다른 키다.

6. iPhone 앱의 기본 서버 주소는 `https://aria.hoseop.dev/`다. 설정의 `연결 파일 가져오기`로 비공개 `~/.config/aria/iphone-access.json`을 가져오거나 외부 연결의 Client ID / Client Secret에 **Access Service Token** 값을 저장한다. 기존 설정에 다른 주소가 저장되어 있으면 새 주소로 바꾼다. 앱은 키를 HTTPS 서버 origin별 Keychain에 보관한다. 연결 테스트를 누른다.
7. 인증 키 없이 `/api/events`에 접속했을 때 개인 데이터가 나오지 않는지, 앱에서는 연결과 저장이 성공하는지 확인한다. 이 호스트를 Cache Everything 대상으로 설정하지 않는다.
8. iPhone Wi-Fi를 끄고 모바일 데이터로 일정 추가·수정·삭제를 시험한다. 집에서 해당 날짜 브리핑을 요청해 같은 내용이 나오는지 확인한다.

## iPhone 설치와 현재 검증 범위

Xcode 프로젝트는 `apps/mobile/ios/AiraHomeAI/AiraHomeAI.xcodeproj`다. 실제 iPhone 설치에는 본인의 서명 Team 선택과 기기 연결이 필요하다. 실제 기기 서명/설치는 아직 검증하지 않았다.

설치·키 가져오기·모바일 데이터 확인 순서는 [iPhone 설치 안내](IOS_INSTALL_KO.md)를 따른다. 안정성 보강 후 Swift 테스트 15개, UI 테스트 5개, 서버 테스트 39개와 실제 iPhone 대상 무서명 빌드가 통과했다. 대화/캡처 입력과 초안을 서버/사용자별로 보존하고 중단된 응답은 실패로 처리한다. 일정 생성과 캡처의 재시도에는 서버 완료 기록을 사용해 중복 저장을 방지한다. 실제 iPhone 연결과 서명 인증서가 확인되지 않아 실기기 설치는 남아 있다.

2026-10-05 시뮬레이터 빌드와 Swift 테스트 10개가 통과했다. 연결 키가 해당 HTTPS origin에만 붙는 검사도 포함한다. 이전 앱 화면 테스트 2개와 임시 DB의 일정 생성·수정·삭제, 다음 날 브리핑 최신 데이터 반영도 검증했다. 운영 DB에 시험 일정을 넣지 않았다.

실제 웨이크워드 감지는 연결된 마이크와 macOS 마이크 권한이 필요하다. `웨이크워드 준비 완료` 상태가 확인돼야 집 음성 입력을 사용할 수 있다. 음성 프로세스가 실행 중인 상태와 실제 마이크가 준비된 상태를 구분한다.

2026-10-05 재시작 후 Anker PowerConf 16kHz 마이크 스트림과 `웨이크워드 준비 완료` 로그를 확인했다. 로컬 언어 모델 `qwen3.5:4b`, 알람 worker, proactive scheduler, watchdog도 정상이다. 실제 사용자의 목소리 인식 성공과는 구분한다.

외부 HTTP 검사 21개가 통과했다. 키 없는 GET/POST/OPTIONS, 잘못된 키·Secret·가짜 JWT는 401이었다. 정상 키의 상태·일정·프로필 조회는 200, 정상 키로 접근한 관리·금융 경로는 403이었다. SSE 답변도 200으로 완료됐고 직접 로컬 문서는 200, 프록시 헤더가 있으면 403이었다. 서버 회귀 검사 28개는 임시 DB에서 통과했다. 자세한 기록은 `docs/evaluation/2026-10-05-external-access-security.json`에 있다.

## 접속 중지와 키 분실 대응

폰을 잃어버리거나 키가 노출되면 Cloudflare Access → Service credentials에서 `ARIA iPhone` 토큰을 비활성화한다. 만료 전에 새 키를 발급하고 폰의 연결 키를 교체한다. 새 키를 허용 정책에 추가한 뒤 연결 확인을 하고, 기존 키는 비활성화한다. 공개 연결 전체를 중지하려면 Tunnel의 `aria.hoseop.dev` 경로를 제거한다. `tools/home_service.py remove`는 집 음성 비서까지 중지하므로 외부 연결만 중지할 때는 사용하지 않는다.

토큰을 가진 기기는 ARIA의 일정·기억·생활 기록을 조회하고 수정할 수 있다. 기기 잠금과 Keychain, Cloudflare 계정의 MFA를 유지한다. 이 배포 검증은 ARIA 경로를 대상으로 하며 Mac의 다른 서비스나 공유기 설정 전체에 대한 보안 감사는 아니다. 실제 iPhone 서명·설치와 모바일 데이터 사용 검증은 아직 남아 있다.
