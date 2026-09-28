# 로컬 우선·최소 비용 모드

ARIA는 기본적으로 `ARIA_ALLOW_PAID_AI=false`로 동작한다. `OPENAI_API_KEY`가 환경에
남아 있어도 일반 대화, 로컬 STT 실패, 로컬 TTS 실패 때문에 OpenAI API를 자동 호출하지
않는다.

다음 기능은 LLM 없이 로컬 규칙과 DB만 사용한다.

- 일정·할 일·알람의 일반적인 등록과 조회
- 몸무게와 물 섭취 기록·조회
- 취침과 기상 기록
- 1~10점 컨디션 기록
- 인사, 감사, 작별, 짧은 감정 표현
- 시각 확인과 기존 규칙 기반 생활 명령

일반 대화가 더 필요하면 Ollama를 연결한다.

```dotenv
LOCAL_LLM_CHAT_MODEL=qwen3:8b
LOCAL_LLM_URL=http://127.0.0.1:11434/v1
ARIA_ALLOW_PAID_AI=false
```

특정 질문 한 번만 OpenAI로 보내려면 다음처럼 명시한다.

```text
온라인 AI로 답해줘: 제주도 2박 3일 준비물을 짧게 정리해줘
GPT로 물어봐줘: 이 문장을 자연스럽게 고쳐줘
```

모든 미처리 일반 대화를 OpenAI로 자동 폴백하는 기존 방식이 필요할 때만
`ARIA_ALLOW_PAID_AI=true`로 바꾼다. 음성 클라이언트의 STT·TTS도 이 스위치와
각각의 `USE_LOCAL_STT`, `USE_LOCAL_TTS` 설정을 함께 따른다.
