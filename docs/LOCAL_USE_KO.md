# ARIA 로컬 사용 안내

기준일: 2026-10-03. 집 PC 음성과 iPhone 텍스트 앱이 같은 중앙 서버 DB를 읽고 쓰는 구성을 기준으로 한다. 상시 실행·외부 접속의 현재 절차는 [집/모바일 연동 안내](HOME_MOBILE_SYNC_KO.md)를 따른다.

## 실행

이 Mac에는 `.venv`와 필요한 패키지 및 로컬 음성 인식 모델을 준비했다. 웨이크워드는 `base`, Apple Silicon 명령 인식은 MLX 경로를 우선 사용한다.

저장소 루트에서:

```sh
./run-local.sh --lan
```

서버, 음성 클라이언트, 웹 화면과 설치된 Ollama 로컬 모델이 함께 시작된다. 이 Mac은 qwen3.5:4b를 사용하며 모델과 해석 프롬프트를 먼저 워밍업한다. AI API 키는 필요하지 않고, 유료 AI 폴백은 환경변수/명시적 요청으로도 허용되지 않는다. `/health`의 `ai_policy`와 `local_ai`에서 무료 정책과 모델 준비를 확인할 수 있다. 일반 대화와 새 표현의 실행 예시는 [생활 비서 안내](PERSONAL_ASSISTANT_KO.md), 실제 시험 결과는 [로컬 모델 평가](LOCAL_AI_EVALUATION_KO.md)를 참고한다. 터미널을 유지하고 종료할 때 Ctrl+C를 누른다. Mac과 서버가 켜져 있어야 저장과 조회가 가능하다.

웹만 쓰려면:

```sh
./run-local.sh --lan --no-voice
```

새 컴퓨터에서는 Python 3.12로 한 번 설치한다:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-local.txt
```

## 음성 등록

터미널의 `웨이크워드 준비 완료` 표시 후 "아리아"라고 부른다. 응답 신호를 들은 뒤 명령을 말하거나 한 번에 "아리아 내일 오후 세 시에 병원 일정 등록해줘"라고 말한다.

- "내일 오후 세 시부터 네 시 반까지 병원 일정 등록해줘"
- "우유 사기 할 일 추가해줘"
- "모레 오전 일곱 시에 알람 맞춰줘"
- "메모해줘 우산 챙기기"
- "내일 오후 여섯 시에 운동 일정 등록해줘"

시간이 빠지면 되묻는다. 서버/네트워크 오류가 난 경우 화면에서 저장 여부를 확인하고 다시 요청한다. 응답을 못 받았더라도 서버에서 저장을 끝냈을 수 있으므로 바로 같은 명령을 반복하면 중복될 수 있다.

`VOICE_ACCESS_MODE=owner`, `WAKE_SPEAKER_GATE=true`이면 등록된 주인 목소리를 확인한다. 프로필이 없으면 "내 목소리 등록해줘"로 등록할 수 있다. 최초 주인 등록 전에는 화자 제한이 적용되지 않는다.

실제 호출만 시험하려면 실행 중인 음성 클라이언트를 종료한 뒤:

```sh
.venv/bin/python tools/check_wake.py --seconds 30
```

마이크 연결과 macOS 시스템 설정 → 개인정보 보호 및 보안 → 마이크 권한을 확인한다. `apps/pc-assistant/.env`의 `INPUT_DEVICE`, `OUTPUT_DEVICE`가 실제 연결 장치를 가리켜야 한다. 장치 번호는 재연결 때 바뀔 수 있으므로 마이크는 `INPUT_DEVICE=Anker PowerConf`처럼 이름을 지정할 수 있다. 진단 결과는 기기의 실제 연결 상태에 따라 달라진다.

## 휴대폰 앱

기존 SwiftUI iPhone 앱을 사용한다. 같은 Wi-Fi 시험에서는 앱 설정의 서버 주소에 `http://<Mac IP>:8000/`를 넣는다. `localhost`는 휴대폰 자신이므로 Mac IP를 사용한다. 외부 연결을 구성한 뒤에는 집 안과 밖에서 같은 HTTPS 도메인을 사용한다.

앱 캘린더에서 일정 추가와 행 선택 후 수정·삭제를 사용한다. 모바일은 텍스트 전용이며 마이크/STT/TTS/웨이크워드는 추가하지 않는다. `/web`은 보조 웹 화면이며 브라우저 음성 입력도 제거했다.

웹/PC 음성/iOS 앱은 동일한 서버와 `user_id`를 사용해야 한다. 기본값은 `default`이고 주인 화자 `owner`의 새 기록도 이 값으로 저장한다. 과거 `owner` 기록을 보려면 웹 사용자 설정 또는 iOS 사용자 ID를 `owner`로 바꾼다. 기록을 자동 이전하거나 삭제하지 않는다.

시뮬레이터에서 앱 조회와 일정 생성·수정·삭제를 검증했다. 실제 iPhone 서명·설치와 외부 데이터 연결은 별도 확인이 필요하다.

## 밖에서 접속

도메인만 사거나 Cloudflare DNS만 연결해서는 집의 서버에 접근할 수 없다. Mac에서 **서버 + cloudflared Tunnel**이 계속 실행되어야 한다.

구성은 `iPhone 앱 → HTTPS 도메인 → Cloudflare Access 서비스 인증 → Tunnel → Mac의 http://127.0.0.1:8000`이다. Tunnel은 집에서 Cloudflare로 나가는 연결을 사용하므로 공유기 포트포워딩이 필요 없다. [Cloudflare Tunnel 공식 문서](https://developers.cloudflare.com/tunnel/).

외부 호스트 전체에 Access를 적용하고 ARIA iPhone용 Service Token만 허용하는 Service Auth 정책을 사용한다. `/web`뿐 아니라 API와 관리 경로도 모두 보호해야 한다. 앱은 Client ID/Secret을 HTTPS origin별 Keychain에 저장해 요청에 포함한다. [서비스 인증 설정](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/).

Cloudflare 계정과 실제 도메인/Tunnel/Access 설정은 아직 연결하지 않았다. 앱 인증 코드와 Mac의 Tunnel 실행 도구는 준비했다. 도메인 연결 후 앱 서버 주소를 `https://<ARIA 도메인>/`으로 설정한다. DB는 계속 Mac에 저장된다.

## 검증 범위

운영 DB를 건드리지 않는 임시 DB로 일정·할 일·알람·메모 저장과 모바일 API 조회를 확인한다. 오류 안내, 사용자 분리, 날짜/시간 범위, 시간 되묻기, 충돌 확인, 웨이크워드 상태/화자 게이트도 회귀 테스트한다.

로컬 Whisper `base` 모델에 합성 음성 "아리아", "아리야", "아리아 + 등록 명령"을 입력하여 감지했고, "마리아"는 감지하지 않았다. 실제 사용자 목소리·방 소음·마이크 거리의 신뢰도는 연결된 마이크에서 `check_wake.py`로 확인해야 한다.
