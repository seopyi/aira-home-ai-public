# Mac 메모리와 응답 지연 조정

적용일: 2026-10-05, Mac mini M4 16GB. 기존 실행 중인 앱을 보존하면서 ARIA와 Docker의 메모리를 조정했다.

## 원인과 적용

- Docker VM은 약 8.1GB, 컨테이너 합계는 약 2.4GB였다. Docker Desktop Resources의 Memory Limit을 7.9GB에서 4GB로 적용했다. 기존 6개 컨테이너와 볼륨을 보존했고 재시작 후 모두 실행되며 OOM 종료가 없었다.
- 음성 클라이언트는 약 2.7GB였다. 명령 STT를 같은 large-v3-turbo 계열의 8비트 모델로 전환하고, MLX의 해제된 텐서 캐시를 128MiB로 제한했다. 재시작 후 음성 프로세스의 메모리 footprint는 약 1.4GB였다. 실제 활성 모델 텐서의 메모리 상한을 제한하지 않는다.
- 기존 언어 모델 요청은 `keep_alive=-1`로 메모리를 계속 유지했다. 기본값과 시작 워밍업을 `2m`으로 통일해 마지막 모델 요청 후 2분이 지나면 해제한다. qwen3.5:4b와 4096 문맥 크기는 유지한다. 해제 후 첫 일반 대화에는 모델을 다시 읽는 시간이 추가된다.
- PC의 실제 `.env`는 서버 응답 제한이 5초였다. 당시 모델 생성만 4.69~5.52초, STT는 16.99~75.35초였다. 기본 및 현재 설정을 30초로 바꾸고 대화 요청은 오래된 5초 설정에서도 최소 30초를 기다린다. 같은 요청을 자동으로 반복 실행하지 않는다.

## 이 Mac의 설정

PC `.env`의 성능 관련 항목만 변경했다. 변경 전 사본은 저장소 밖 `~/.config/aria/performance-backups`에 권한 0600으로 보관한다.

```dotenv
ARIA_SERVER_TIMEOUT_SEC=30
STT_BACKEND=mlx
MLX_STT_CACHE_LIMIT_MB=128
LOCAL_LLM_KEEP_ALIVE=2m
```

`MLX_STT_MODEL`은 `~/.local/share/aria/stt/whisper-large-v3-turbo-8bit`의 절대 경로다. 공개 MLX 모델 revision `62103fc276a35fdc76e318f314d8ff47987fba89`를 사용했다. 설치된 mlx-whisper가 `weights.safetensors`를 읽으므로 해당 이름을 공개 모델의 `model.safetensors`에 연결했다. 새 Mac은 모델을 별도로 준비해야 하며 저장소 기본 경로는 기존 MLX 모델을 유지한다.

## 검증

- 관련 회귀 및 무료 정책·외부 접속 보안 테스트 57개 통과.
- [합성 일정/할일/알람 음성](evaluation/2026-10-05/voice-8bit.json): 15개 모두 대상·시각 보존, 처리 중앙값 0.913초. 무음·키보드·팬 단독 입력 3개는 빈 결과.
- [합성 짧은 답변](evaluation/2026-10-05/voice-8bit-short.json): 6개 모두 핵심어 보존, 중앙값 0.867초. 매우 작은 취소 발화는 문장 전체가 정확하지 않았으므로 실제 사용자 인식률을 의미하지 않는다.
- 재시작한 서버의 일정 조회 0.085초, 실제 로컬 모델을 사용하는 응원 요청 4.208초. 2분 유휴 뒤 `/api/ps`의 모델 목록이 빈 것을 확인했고, 해제된 모델을 다시 읽는 첫 대화는 9.303초에 완료했다. 요청 모두 `mutated=false`였다. [런타임 측정 기록](evaluation/2026-10-05/memory-runtime.json)을 참고한다.
- Anker PowerConf 마이크 준비, 서버 알람·프로액티브·watchdog 활성, 웹사이트 HTTP 200 확인. 외부 인증 헤더를 사용한 ARIA 앱 User-Agent의 `/health` HTTP 200 확인. 서버는 `127.0.0.1:8000`만 수신하고 유료 AI와 클라우드 폴백은 계속 차단된다.

위 수치는 당시 측정값이다. 실제 목소리·마이크 환경의 인식률과 전체 응답 시간을 보장하지 않는다. macOS의 누적 swap 사용량은 모델을 해제해도 바로 0으로 돌아가지 않으므로 현재 swap 입출력과 프로세스 footprint를 함께 본다.
