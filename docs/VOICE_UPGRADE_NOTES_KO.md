# Voice Assistant 업그레이드 노트

## 이 문서를 만든 이유

이 문서는 전용 `wake engine + DSP` 단계로 넘어가기 전에, 현재까지 적용한 음성 UX 개선 사항을 정리한 문서입니다.

주요 목적은 다음과 같습니다.

- 커밋 경계 정리
- 면접/프로젝트 설명 자료
- 이후 리팩토링 참고
- 현재의 `소프트웨어 튜닝 단계`와 다음의 `음성 플랫폼 업그레이드 단계`를 분리해서 설명하기 위함

## 현재 권장 사항

지금까지의 음성 UX 개선은 먼저 커밋하고, 그 다음 단계로 `wake engine + DSP`를 별도 마일스톤으로 진행하는 것이 좋습니다.

이유:

- 현재 작업만으로도 하나의 완결된 마일스톤이 된다
- 웨이크워드 반응, STT 전처리, 응답 흐름, TTS 끼어들기까지 하나의 이야기로 설명 가능하다
- `wake engine + DSP`는 새로운 의존성과 구조 변경이 포함되는 더 큰 아키텍처 단계다
- 둘을 분리하면 커밋 히스토리도 깔끔하고, 면접에서도 설명이 쉬워진다

권장 분리 방식:

1. 현재 음성 UX 튜닝 커밋
2. 다음 브랜치/커밋 시리즈에서 `wake engine + DSP` 통합

## 이번 단계에서 개선한 내용

### 1. 웨이크워드 반응성 개선

목표:

- `아리아` 호출에 더 빠르게 반응하게 만들기
- "불렀는데 안 깬다"는 느낌 줄이기

적용한 내용:

- 메인 루프 웨이크 폴링 속도 개선
- 웨이크 직후 즉시 ack(반응음/짧은 응답) 지원
- 웨이크 후 리스너 pause 시간 축소
- `아리아 오늘 일정 알려줘` 같은 문장을 한 번에 이어갈 수 있도록 carry-over 흐름 추가

효과:

- 웨이크워드 이후 지연 감소
- 같은 말을 다시 반복해야 하는 경우 감소
- 완전히 분리된 2단계 대화보다 더 비서처럼 느껴지는 UX

### 2. 웨이크워드 감지 품질 개선

목표:

- 웨이크 감지가 쉽게 깨지지 않도록 만들기
- `아리아`의 흔한 오인식에도 좀 더 견고하게 대응하기
- 짧은 웨이크 전용 발화 처리 강화

적용한 내용:

- 자주 잘못 들리는 호출어 alias 대응
- 정규화된 텍스트 기준 매칭
- 단순 exact 포함 검사 대신 fuzzy keyword scoring 적용
- 짧은 웨이크 전용 발화에 대한 별도 처리
- 발화 시작 부분이 잘리지 않도록 overlap/lead-in buffering 적용

효과:

- `아리아`, `아리아야`, `야 아리아` 감지 안정성 향상
- 비슷하게 잘못 인식된 경우에도 복원 가능성 증가
- 호출어만 짧게 말했을 때의 반응성 개선

### 3. STT 전 오디오 전처리 강화

목표:

- 작은 목소리나 잡음 섞인 입력에서도 STT가 덜 흔들리게 만들기

적용한 내용:

- DC offset 제거
- 가벼운 noise gate
- 완만한 normalization
- 캡처 구간 앞뒤 fade-in/fade-out 적용
- 메인 STT 경로와 웨이크 경로 모두에 유사한 전처리 적용

효과:

- STT 입력 신호 품질 안정화
- 작은 목소리에서 덜 취약해짐
- 신호 레벨 차이 때문에 실패하는 경우 감소

### 4. 웨이크 단계의 음성/잡음 구분 강화

목표:

- 키보드 소리, 짧은 충격음, 비음성 신호를 웨이크 단계에서 더 잘 버리기

적용한 내용:

- RMS, zero-crossing rate, spectral flatness, crest factor, activity ratio 기반 분석
- 너무 짧거나 활동량이 적은 비음성 구간 제거
- 단일 고정 threshold 대신 adaptive noise-floor tracking 적용

효과:

- 키보드/충격음에 과하게 반응하는 경우 감소
- 음성다운 신호와 그렇지 않은 신호를 더 잘 구분

### 5. 명령 텍스트 후처리 정규화

목표:

- 한국어 시간/알람 표현을 STT 이후 더 안정적으로 해석하기

적용한 내용:

- 한글 숫자 표현 정규화
- `아홉시`, `열한시 반`, `두시간 뒤` 같은 표현 변환
- `마쳐줘` -> `맞춰줘` 같은 알람 관련 흔한 오인식 보정
- 정규화된 텍스트를 downstream rule 처리와 대화 저장에 사용

효과:

- 알람/시간 명령 처리 안정성 향상
- 로컬 rule 기반 핸들러가 더 구조화된 입력을 받게 됨
- STT의 작은 표현 차이 때문에 실패하는 경우 감소

### 6. 명령 녹음 종료 타이밍 개선

목표:

- 사용자가 실제로 말하기도 전에 녹음이 끝나는 문제 줄이기

적용한 내용:

- 실제 speech가 관측된 뒤에만 command VAD 종료가 가능하도록 수정
- speech 시작 후 silence 처리 기준을 더 관대하게 조정

효과:

- 사용자가 말하기도 전에 녹음이 끝나는 경우 감소
- 자연스러운 망설임/생각 시간 처리 개선

### 7. TTS 끼어들기(barge-in) 1차 기반 구축

목표:

- AI가 말하는 도중 사용자가 말을 끊고 들어올 수 있는 스마트 스피커형 UX에 더 가까워지기

적용한 내용:

- 로컬 TTS playback stop 함수 추가
- TTS 재생 중 barge-in 감시기 추가
- 사용자 음성 감지 시 TTS 정지
- 끼어들기 후 command capture 재시작
- 메인 답변뿐 아니라 짧은 잡음 응답 멘트에도 동일 흐름 적용

효과:

- "AI가 내 말을 덮고 계속 말한다"는 느낌 완화
- 더 자연스러운 음성 비서 상호작용에 가까워짐

## 이번 단계에서 핵심 파일

- `voice_assistant.py`
- `wake_word_listener.py`
- `local_stt.py`
- `local_tts.py`

보조 설정 의존성:

- `config.py`

## 이번 단계가 아닌 것

이번 단계는 아직 완전한 스마트 스피커급 음성 스택은 아닙니다.

아직 완전히 제공하지 못하는 것:

- dedicated wake engine
- full DSP chain
- real acoustic echo cancellation
- streaming STT partial captions
- production-grade always-listening wake pipeline

## 왜 지금 커밋하는 게 좋은가

지금 커밋하면 이번 단계는 하나의 완결된 이야기로 설명됩니다.

- 웨이크워드 반응성 개선
- speech/noise 구분 강화
- STT 후처리 정규화
- 1차 끼어들기 지원

반대로 `wake engine + DSP`까지 묶어서 커밋하면:

- 의존성 변화와 구조 변화가 기존 튜닝과 섞인다
- 면접 설명이 흐려진다
- 회귀(regression) 디버깅이 어려워진다

## 권장 커밋 범위

이번 음성 마일스톤 커밋에는 다음 파일 위주로 묶는 것이 좋습니다.

- `voice_assistant.py`
- `wake_word_listener.py`
- `local_stt.py`
- `local_tts.py`
- 필요하면 `config.py`
- 이 문서

같이 묶지 않는 것이 좋은 것:

- 로그 파일
- 생성된 오디오 파일
- 웹 관련 별도 변경
- DB/bootstrap 관련 별도 변경

## 추천 커밋 메시지

예시:

`feat: improve wake-word responsiveness, STT normalization, and TTS interruption`

대안:

- `feat: tune wake-word detection and command carry-over`
- `feat: normalize Korean alarm/time STT input`
- `feat: add first-pass interruptible TTS behavior`

## 면접에서 설명하기 좋은 버전

### 무엇을 개선했는가

짧게 답하면:

> 기존 음성 파이프라인을 바로 갈아엎기 전에, 먼저 웨이크워드 반응성, 한국어 오인식 내성, 가벼운 오디오 전처리, 시간/알람 후처리 정규화, 그리고 TTS 끼어들기 1차 흐름을 개선했습니다.

### 왜 단계적으로 진행했는가

짧게 답하면:

> 소프트웨어 튜닝 단계와 플랫폼 교체 단계를 분리했습니다. 먼저 기존 파이프라인에서 체감 성능을 끌어올린 뒤, 다음 단계에서 dedicated wake engine과 DSP를 별도 아키텍처 마일스톤으로 가져가려 했습니다.

### 앞으로 남은 것은 무엇인가

짧게 답하면:

> 다음 큰 단계는 dedicated wake engine과 DSP를 붙이고, 이후 streaming STT와 echo 제어를 강화해서 스마트 스피커급 경험에 더 가까워지는 것입니다.

## 다음 단계

다음 단계는 별도의 마일스톤으로 가는 것이 좋습니다.

### Phase 2 목표

- dedicated wake engine
- DSP front-end
- stronger echo/noise handling
- possible streaming STT path

### 왜 별도 커밋 시리즈가 필요한가

- 의존성이 바뀜
- 아키텍처가 바뀜
- 웨이크 감지 설명 방식 자체가 달라짐
- 현재 튜닝된 baseline과 비교/벤치마크가 쉬워짐

## 결론

지금은 커밋하기 좋은 시점입니다.

현재 작업은 이미 충분히 크고, 하나의 마일스톤으로 설명 가능하며, 면접에서도 분명하게 말할 수 있습니다.

그 다음 `wake engine + DSP`를 별도 단계로 가져가는 것이 가장 깔끔합니다.
