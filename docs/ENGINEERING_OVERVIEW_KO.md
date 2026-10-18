# ARIA Home AI: 설계와 검증 근거

집에서 말로 등록한 일정이 외부의 휴대폰에도 보이고, 휴대폰에서 수정한 내용이 집의 음성 브리핑에 반영되는 개인 비서다. 중앙 서버는 데이터와 실행 결정을 맡고, PC와 iPhone은 각 장치에 필요한 입력·출력을 담당한다.

## 구조

```mermaid
flowchart LR
    Voice[PC: 웨이크워드·로컬 STT/TTS] --> Server[FastAPI 중앙 서버]
    Phone[iPhone: 텍스트·일정·목표·내 사이트] --> Access[Cloudflare Access / Tunnel]
    Access --> Server
    Web[웹 대시보드] --> Server
    Server --> DB[(공유 DB)]
    Server --> Local[로컬 언어 모델]
    Server --> Site[My website 읽기 API]
```

iPhone에 별도 일정 DB를 복제하지 않는다. 같은 서버·사용자 ID로 조회하므로 두 장치의 변경은 중앙 데이터에 반영된다. 서버가 꺼지면 새 조회·저장은 실패하며, iOS의 대기 입력은 연결 복구 후 재시도하는 구조다.

## 설계 선택과 코드 근거

| 문제 | 구현한 선택 | 확인할 코드·테스트 |
|---|---|---|
| 자연어의 모호한 대상·시간을 곧바로 저장하면 잘못된 데이터가 생긴다 | 로컬 모델의 제안을 원문·사용자별 실제 레코드와 대조하고 부족한 정보는 되묻는다 | `apps/server/local_language.py`, `local_actions.py`, `tests/test_free_local_language.py` |
| 복합 명령 일부만 실행되거나 확인 중 대상이 바뀔 수 있다 | 실행 전 재검증, DB 트랜잭션, 변경 스냅샷과 되돌리기 | `apps/server/command_plan.py`, `aria_core/db/connection.py`, `tests/test_assistant_plans.py` |
| 응답이 끊긴 뒤 재전송하면 일정이 중복될 수 있다 | 사용자·요청 ID별 처리 영수증과 입력 해시를 영속화한다 | `apps/server/request_receipts.py`, `aria_core/db/assistant_state.py`, `tests/test_mobile_retry_receipts.py` |
| 앱 재실행·서버 전환으로 작성하던 내용이 섞이거나 사라진다 | 서버·사용자별 초안과 대기 입력을 보존하고 완료된 응답만 성공으로 처리한다 | `PendingInputStore.swift`, `AssistantStreamDecoder.swift`, `MobileStabilityTests.swift` |
| 외출 중 집 스피커가 울리거나 목표를 반복해서 재촉한다 | 집/외출 상태 공유, 재생 중 차단, 야간·음성 간격 제한, 미전달 상태 보존 | `aria_core/home_audio.py`, `aria_core/db/home_mode.py`, `tests/test_home_mode_goal_checkins.py` |
| 유료 AI 설정이나 네트워크 우회가 로컬 정책을 깨뜨릴 수 있다 | 로컬 모델·loopback URL만 허용하고 프록시·리다이렉트와 유료 호출을 차단한다 | `aria_core/ai_policy.py`, `local_ai.py`, `tests/test_free_local_language.py` |
| 공개 접속 경로로 관리 기능이나 민감한 기록이 노출될 수 있다 | 관리 경로 직접 로컬 접속 제한, 금융 전용 인증, HTTPS origin에 한정한 Keychain 키 사용 | `apps/server/security.py`, `finance_service.py`, `ServerAccessStore.swift`, 보안 계약 테스트 |
| 외부 수집 실패가 정상적인 빈 결과처럼 보일 수 있다 | 출처 필드를 정규화하고 오프라인·미설정·갱신 실패를 구분한다 | `aria_core/integrations/my_website.py`, `SitesView.swift`, `tests/test_connected_sites.py` |

Swift 파일은 `apps/mobile/ios/AiraHomeAI` 아래에 있다. 금융 장부는 사용자가 기록한 금액만 합산하며, My website의 모의매매 계정과 분리한다.

## 검증과 재현

계약 테스트는 임시 DB, 합성 발화, 모의 장치·모델 호출을 사용한다. 운영 DB나 실제 사용자 음성으로 시험 데이터를 만들지 않는다.

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
```

Linux에서는 PortAudio와 libsndfile 시스템 라이브러리가 필요하다. GitHub Actions의 Python 3.11/3.12 작업에 설치 절차가 있다. 모델 가중치 다운로드와 실제 마이크는 계약 테스트에 필요하지 않다.

2026-10-18 새 가상환경과 별도 소스 폴더에서 323개 테스트 중 322개가 통과했다. MLX가 없는 환경의 선택 기능 검사 1개는 건너뛰었다. Swift 단위 검사, 시뮬레이터 화면 검사와 실기기 확인은 별도로 구분하며 최신 범위는 [iOS 현재 상태](IOS_CURRENT_STATE_KO.md)에 기록한다.

`tools/evaluate_*`와 `docs/evaluation`에는 로컬 모델·음성·대화 흐름의 평가 도구와 과거 실행 결과가 있다. 해당 결과는 명시된 모델·장비·회귀 세트에서의 측정이며, 이번 커밋 정리에서 모든 모델 평가를 다시 실행한 것은 아니다.

## 현재 한계

- 가정의 중앙 서버와 네트워크가 실행 중이어야 외부 앱의 새 요청을 처리한다.
- 합성 음성·텍스트 회귀 결과를 실제 방 안에서의 음성 인식률로 해석할 수 없다.
- iPhone의 마이크·음성 응답과 실제 백그라운드 푸시는 현재 제공·검증 범위에 포함되지 않는다.
- 기존 앱의 실기기 설치·연결은 확인했지만, 내 사이트 추가 버전의 실기기 업데이트와 LTE 전환은 별도 확인이 필요하다.
- My website 연동은 읽기 기능이다. 외부 사이트 수정이나 개발 작업 자동 위임은 구현하지 않았다.
