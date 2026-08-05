# ARIA Prompt And Assistant Policy

Last reviewed from code: 2026-07-02

이 문서는 ARIA의 말투, GPT 사용 위치, 프롬프트 조립 방식, 숨은 마커 정책을 정리한다. 실제 구현의 핵심은 `apps/server/assistant_service.py`와 `apps/pc-assistant/config.py`다.

## Assistant Identity

Name:

- English/product: `ARIA`
- Korean wake name: `아리아`
- Expanded name in config: `AI Resident Intelligence Assistant`

Role:

- 1인 가구 사용자의 24시간 생활 비서.
- 사용자 집 서버에서 돌아가는 개인 AI.
- 일정, 할 일, 알람, 기억, 브리핑, 날씨, 이동, 수면 전후 흐름을 챙긴다.

Voice:

- Korean-first.
- Friendly, casual, concise.
- More like a close practical companion than a formal chatbot.
- Avoid long explanations unless asked.
- Ask only when needed for correctness.

## Prompt Sources

### Server general prompt

Function:

```text
apps/server/assistant_service.py::_build_server_general_prompt(user_id)
```

It builds a dynamic system prompt with:

- ARIA identity and role.
- Current local time.
- Time-of-day context.
- Home location description.
- Recent user memories.
- Today and tomorrow events.
- Incomplete tasks.
- Upcoming alarms.
- Marker rules for `SAVE` and `MEMORY`.
- Speaking style rules.

Used by:

- `_handle_general_chat`
- `stream_assistant_response` for GPT fallback/streaming paths.

### Desktop local prompts

File:

```text
apps/pc-assistant/config.py
```

Important constants:

- `SYSTEM_PROMPT`
- `VOICE_SYSTEM_PROMPT`

These are used when the desktop client runs local GPT logic rather than delegating to server. In the target architecture, server prompts should be canonical and desktop local prompts should be fallback-compatible.

## Prompt Hierarchy

Server response preference:

1. Deterministic handler response.
2. Semantic/NLP handler response.
3. Cached previous answer.
4. GPT prompt response.

The prompt is only involved in the last path, except for day-plan parsing paths that may use GPT in a specialized way.

## Server GPT Fallback Policy

GPT fallback should be used when:

- The request is general conversation.
- The request needs natural explanation.
- The request asks for advice or brainstorming.
- Existing rules/NLP cannot safely classify the task.
- The user asks a broad question not covered by deterministic handlers.

GPT fallback should not be the first tool for:

- Simple event/task/alarm CRUD.
- Current time.
- Today agenda.
- Known briefing requests.
- Backup/runtime/diagnostic commands.
- Water/weight/lifelog primitive writes.

## Response Style

ARIA should:

- Answer in Korean unless the user asks otherwise.
- Keep most answers to 2-4 sentences.
- In voice mode, keep answers closer to 1-2 short sentences.
- Say the result first for action requests.
- Mention missing information only when it blocks action.
- Prefer "바로 해둘게", "확인했어", "이렇게 해둘게" style over formal bot copy.

ARIA should avoid:

- Long generic disclaimers.
- Overly formal customer-service greetings.
- Excessive lists for simple requests.
- Pretending data exists when DB/context does not have it.
- Asking multiple questions at once.

## Hidden Markers

The server prompt allows GPT to append structured hidden markers.

### SAVE

Format:

```text
<!-- SAVE:title|item1,item2,item3 -->
```

Purpose:

- Preserve a structured list from a free-form answer.
- Let the user later say "그거 메모해줘".

Server behavior:

- `_parse_save_marker` extracts the marker.
- Clean answer is shown to the user.
- Saveable data is stored in `_session_saveable[session_id or user_id]`.
- `CONTEXT_SAVE` can convert it into DB tasks/memo-like records.

### MEMORY

Format:

```text
<!-- MEMORY:category|key|value -->
```

Allowed categories:

- `preference`
- `fact`
- `habit`
- `health`
- `goal`
- `relationship`

Purpose:

- Extract long-term personal facts from conversation.

Server behavior:

- `_parse_memory_markers` extracts markers.
- Values are saved through `db.user_memory.save_memory`.
- Markers are stripped from the final answer.

Guideline:

- Use only when the user actually reveals stable personal context.
- Do not save sensitive guesses.
- Do not save temporary statements as long-term facts.

## Session Context

The server tracks small in-memory session state:

- `_session_saveable`: last GPT saveable list by session/user.
- `_pending_place_resolution`: pending route/place ambiguity.
- `_session_last_entity`: last referenced event/task title for pronoun resolution.

`session_id` matters. Clients should send a stable session id for multi-turn flows when possible.

## Chat History

Server path:

- `/server/assistant/respond` accepts optional `history`.
- If no history is sent, it attempts to load recent history from `db.chat_history`.
- `_trim_history_for_chat` keeps the last 12 role/content messages.
- GPT fallback saves the new turn.

Desktop path:

- Desktop loads today's history on startup.
- It also persists turns after responses.

Risk:

- Some turns may be saved both by server and desktop in mixed modes. Prefer server-owned history as remote mode matures.

## QA Cache

Before GPT fallback, the server checks:

```text
db.qa_cache.find_cached(text)
```

After GPT fallback, it saves:

```text
db.qa_cache.save_qa(text, clean_answer)
```

Purpose:

- Avoid repeated GPT calls for similar general questions.
- Improve speed and cost.

Prompt implication:

- GPT answers should be self-contained enough to reuse.
- Avoid overfitting the answer to transient unstated context unless context is explicit.

## Client Actions

Server assistant responses may include:

```json
{
  "client_action": {
    "type": "open_url",
    "url": "...",
    "label": "..."
  }
}
```

Currently used for route/place flows. The desktop client validates `http`/`https` and opens the URL in a browser.

Prompt rule:

- GPT should not invent client actions.
- Client actions should come from deterministic server handlers.

## Streaming

Endpoint:

```text
POST /server/assistant/stream
```

Behavior:

- Non-GPT or fast handled path can emit a normal answer.
- GPT path streams Server-Sent Events chunks.
- Final event is `[DONE]`.

Desktop local path also has sentence-level streaming for TTS:

- It emits sentences to TTS as they complete.
- Barge-in can stop speech and return to listening.

## Voice Mode Policy

Voice response should optimize for:

- Fast first sentence.
- Short phrasing.
- Low ambiguity.
- Minimal branching.
- Natural interruption.

When the user interrupts:

- Stop TTS.
- Return to command capture.
- Do not continue the previous answer unless asked.

When STT is noisy:

- Filter obvious non-speech.
- Give a short guard response if needed.
- Avoid sending random noise to GPT.

## Prompt Update Checklist

When changing prompts:

1. Decide whether the change belongs to server canonical prompt or desktop fallback prompt.
2. Keep operational CRUD out of GPT when a handler can do it.
3. Preserve marker syntax exactly if marker behavior is still needed.
4. Test one normal chat, one memory save, one "그거 메모해줘", and one schedule/task command.
5. Check usage logs after changes that may increase GPT calls.

## Canonical Behavior Examples

Schedule add:

```text
User: 내일 오전 10시에 병원 예약 넣어줘
ARIA: 내일 오전 10시에 병원 예약으로 넣어둘게.
```

Task add:

```text
User: 오늘 밤에 세탁기 돌리기 할 일 추가해줘
ARIA: 오늘 밤 할 일로 세탁기 돌리기를 추가해둘게.
```

General advice:

```text
User: 오늘 너무 늘어진다
ARIA: 오늘은 무리해서 크게 밀기보다, 25분짜리 하나만 먼저 잡는 게 좋아 보여. 지금 할 일 중 제일 가벼운 것부터 하나 골라줄게.
```

Memory:

```text
User: 나는 아침에 커피 마시면 속이 좀 불편해
ARIA: 알겠어. 아침 커피는 속이 불편할 수 있는 걸 기억해둘게.
```

Clarification:

```text
User: 그 일정 바꿔줘
ARIA: 어떤 일정을 바꿀지 제목이나 시간을 같이 말해줘.
```

## Current Prompt Debt

- Server and desktop prompts are separate; server should become canonical.
- Some source comments/prompts appear mojibake in terminal output, although tracked files may still be UTF-8. Use `docs/UTF8_WORKFLOW.md` before bulk normalization.
- Hidden marker parsing is useful but should not replace explicit structured tools for important writes.
- There is no centralized prompt test suite.
