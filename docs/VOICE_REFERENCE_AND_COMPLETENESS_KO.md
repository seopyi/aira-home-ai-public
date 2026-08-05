# ARIA Voice Reference And Completeness

이 문서는 음성 비서 기능을 개발할 때 무엇을 참고하고, 현재 어디까지 완성됐는지 헷갈리지 않게 보기 위한 기준표다.

## 결론

지금 ARIA 음성 기능은 "동작 가능한 개인용 PC 음성 비서" 단계다.

완성도 기준으로 보면:

- 근거리 PC 마이크 명령 처리: 70%
- 한국어 STT 보정/명령 정규화: 65%
- 주변소음 소프트웨어 보정: 60%
- 제품급 스마트스피커처럼 먼 거리에서 항상 듣기: 35%
- 사용하면서 자동으로 좋아지는 학습 루프: 30%
- 삼성/LG/클로바/지니급 하드웨어 DSP: PC 단일 마이크만으로는 불가, 외장 마이크 배열이나 전용 장치가 필요

즉, 지금 문제는 "기능이 아예 없다"가 아니라, 제품급 음성 비서에서 필요한 계층 중 일부만 구현되어 있다는 점이다.

## 참고하는 레퍼런스

### 1. 공개 제품 문서

대기업 음성 비서의 내부 모델과 DSP 알고리즘은 대부분 공개되지 않는다. 그래서 공식 사이트에서는 완전한 구현 방식이 아니라 기능 방향을 참고한다.

- Samsung Bixby
  - 음성으로 Galaxy 기능과 SmartThings 기기를 제어한다.
  - 공식 주의사항에 발음, 음량, 주변 환경에 따라 성능이 달라질 수 있다고 되어 있다.
  - 참고: https://www.samsung.com/us/apps/bixby/

- NAVER Cloud CLOVA Speech
  - 한국어 음성 인식률, 미디어/전화망 음성 인식, 지속적인 품질 개선을 강조한다.
  - 키워드 부스팅, 인식 후 보정, 실시간 스트리밍 인식을 공개 기능으로 제공한다.
  - 참고: https://www.ncloud.com/product/aiService/clovaSpeech

- LG ThinQ
  - 음성 기반 스마트홈 제어, 사용 패턴/선호 기반 개인화, 무선 업데이트를 통한 기능 개선 방향을 보여준다.
  - 참고: https://www.lg.com/us/lg-thinq/

- KT GiGA Genie
  - 제품 사이트는 공개 정보가 제한적이다.
  - 음성 명령, 스마트홈/미디어 제어, AI 스피커 형태라는 제품 방향을 참고한다.
  - 참고: https://gigagenie.kt.com/

### 2. 산업 표준 구조

공개 제품 문서만으로는 구현을 만들 수 없기 때문에, 실제 설계는 음성 비서의 일반적인 파이프라인을 따른다.

1. 마이크 입력
2. 오디오 품질 측정
3. 잡음 억제
4. VAD, 즉 말소리 구간 검출
5. Wake word 감지
6. STT, 음성을 텍스트로 변환
7. STT 보정
8. 의도 분류
9. 도구 실행
10. TTS 응답
11. 사용자 피드백/오인식 보정 누적

제품급 스마트스피커는 여기에 전용 마이크 배열, beamforming, acoustic echo cancellation, 하드웨어 DSP, 스트리밍 STT, wake engine이 더 붙는다.

## 현재 코드 기준 완성도

### 1. 마이크 입력

상태: 부분 완료

관련 파일:

- `apps/pc-assistant/audio_input.py`
- `apps/pc-assistant/list_audio_devices.py`
- `apps/pc-assistant/config.py`

현재 가능한 것:

- 기본 입력 장치를 자동으로 찾는다.
- 16kHz 입력을 우선 사용한다.
- 입력 장치 목록 확인이 가능하다.

남은 것:

- 마이크별 품질 프로필 저장
- 너무 먼 마이크/노이즈 많은 마이크 자동 제외
- OS별 장치명 변화 대응 강화

### 2. 주변소음 보정

상태: 1차 완료

관련 파일:

- `apps/pc-assistant/audio_enhancement.py`
- `apps/pc-assistant/voice_assistant.py`
- `apps/pc-assistant/local_stt.py`

현재 가능한 것:

- DC offset 제거
- mono float 변환
- pre-emphasis
- 스펙트럼 기반 잡음 억제
- 약한 noise gate
- peak normalization
- fade-in/fade-out
- SNR, RMS, clipping, activity 측정

실제 측정 결과:

```text
quality before: snr=11.1dB
quality after : snr=19.4dB
verdict       : good
```

남은 것:

- 실시간 adaptive noise profile
- 스피커 출력이 마이크로 다시 들어오는 echo cancellation
- 마이크 배열 기반 beamforming
- 팬소리/키보드/TV소리 등 노이즈 종류별 테스트셋

### 3. VAD와 발화 구간 잡기

상태: 부분 완료

관련 파일:

- `apps/pc-assistant/voice_assistant.py`
- `apps/pc-assistant/audio_input.py`

현재 가능한 것:

- 말소리 시작/종료 기준을 조정했다.
- 너무 빨리 녹음이 끊기는 문제를 완화했다.

남은 것:

- 실제 방 환경별 자동 threshold 조정
- 발화 중간 침묵 허용
- 긴 명령과 짧은 명령의 다른 종료 조건

### 4. STT

상태: 부분 완료

관련 파일:

- `apps/pc-assistant/local_stt.py`
- `apps/pc-assistant/config.py`

현재 가능한 것:

- faster-whisper 로컬 STT 사용
- 기본 모델을 `small`로 올려 한국어 인식 안정성 개선
- 약한 로컬 인식일 때 API fallback 가능
- 언어 확률, speech-like 신호를 보고 약한 결과를 걸러낼 수 있다.

남은 것:

- streaming partial transcript
- 모델 크기별 속도/정확도 벤치마크
- 명령 전용 custom vocabulary/keyword boost
- 한국어 숫자/날짜/시간 전용 후처리 강화

### 5. STT 보정

상태: 1차 완료

관련 파일:

- `apps/pc-assistant/stt_corrections.py`
- `apps/pc-assistant/voice_stt_diagnostic.py`
- `apps/server/assistant_service.py`

현재 가능한 것:

- "내 일" -> "내일"
- "마쳐줘" -> "맞춰줘"
- "하리" -> "할 일"
- "알려 조" -> "알려줘"
- 사용자 보정 JSON 추가

예시:

```powershell
python apps\pc-assistant\voice_stt_diagnostic.py --add "내 일=내일"
```

남은 것:

- 사용자가 "방금 그거 틀렸어"라고 말하면 자동으로 보정 후보를 저장하는 기능
- 오인식 빈도 통계
- 명령 실패 시 원문/보정문/선택 도구를 함께 기록하는 리뷰 화면

### 6. 의도 분류와 도구 선택

상태: 부분 완료

관련 파일:

- `apps/pc-assistant/voice_assistant.py`
- `apps/server/assistant_service.py`
- `apps/server/nlp/semantic_router.py`
- `apps/server/nlp/intent_classifier.py`

현재 가능한 것:

- 일정/할 일/날씨/프로필/삭제/조회 계열 키워드 인식 강화
- STT 보정 후 서버 NLP에 전달
- "취소해줘"가 사용자 프로필 수정으로 잘못 가는 문제를 줄였다.

남은 것:

- 음성 명령 전용 intent classifier
- confidence 낮을 때 되묻기
- 같은 문장이 여러 도구 후보를 만들 때 우선순위 규칙 강화

### 7. 사용하면서 좋아지는 구조

상태: 기반만 있음

현재 가능한 것:

- 보정 사전을 추가하면 이후 인식 결과가 좋아진다.
- 서버 입력에서도 보정이 적용된다.

아직 아닌 것:

- Whisper 모델 자체가 자동 재학습되지는 않는다.
- 사용자의 목소리 데이터로 acoustic model을 즉시 fine-tune하지는 않는다.

필요한 다음 단계:

1. 실패 명령 로그 저장
2. 원문 STT, 보정문, 실행된 도구, 성공/실패 결과 기록
3. 자주 틀리는 표현 자동 후보화
4. 사용자가 승인하면 `stt_corrections.json`에 반영

## 왜 개발이 어려워 보이는가

음성 비서는 한 기능처럼 보이지만 실제로는 여러 계층의 실패가 같은 증상으로 보인다.

예를 들어 "내일 8시 알람 맞춰줘"가 실패했을 때 원인은 여러 개일 수 있다.

- 마이크가 너무 작게 녹음했다.
- 주변소음 때문에 SNR이 낮다.
- VAD가 말을 중간에 잘랐다.
- STT가 "내 일"로 들었다.
- 보정이 안 됐다.
- 의도 분류가 알람이 아니라 일반 대화로 보냈다.
- 서버의 시간 파서가 실패했다.
- 도구 실행은 됐지만 응답 UX가 애매했다.

그래서 앞으로는 "음성 인식이 약하다"를 하나로 보지 말고, 위 단계 중 어디가 실패했는지 로그로 분리해야 한다.

## 다음 개발 우선순위

1. 음성 명령 실패 로그 추가
2. 진단 리포트 명령 추가
3. 오인식 보정 후보 자동 생성
4. 명령별 성공률 측정
5. 마이크 품질 캘리브레이션 저장
6. streaming STT 검토
7. echo cancellation 또는 헤드셋/마이크 배열 권장 프로필 추가

## 실무 기준 완료 조건

개발을 "완료"라고 보려면 아래를 통과해야 한다.

- 조용한 방에서 20개 주요 명령 성공률 90% 이상
- 선풍기/키보드/생활소음 환경에서 성공률 75% 이상
- STT 실패 시 원인 로그가 남음
- 자주 틀리는 표현을 보정 사전에 반영 가능
- 마이크 품질이 나쁠 때 사용자가 알 수 있음
- 일정/할 일/알람/날씨/브리핑/취소/삭제 명령이 서로 엉뚱한 도구로 가지 않음

