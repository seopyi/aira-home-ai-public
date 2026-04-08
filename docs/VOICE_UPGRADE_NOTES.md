# Voice Assistant Upgrade Notes

## Why This Document Exists

This file summarizes the voice UX upgrades that were implemented before moving on to a dedicated wake engine and DSP stack.

It is meant for:

- commit planning
- interview/project explanation
- future refactoring notes
- separating the current "software tuning" phase from the next "voice platform upgrade" phase

## Current Recommendation

Commit the current voice UX improvements now, then build `wake engine + DSP` as the next separate phase.

Reason:

- the current work is already a coherent milestone
- it changes wake-word behavior, STT cleanup, response flow, and TTS interruption behavior together
- `wake engine + DSP` will be a larger architectural step with new dependencies and a different explanation story
- separating them gives cleaner commit history and better interview storytelling

Recommended split:

1. Commit current voice UX tuning
2. Create next branch/commit series for wake engine + DSP integration

## What Was Improved In This Phase

### 1. Wake-word responsiveness

Goal:

- make `아리아` react faster
- reduce the feeling of "I called it but it didn't wake up"

Implemented:

- faster wake polling in the main loop
- immediate wake acknowledgement support
- reduced wake-listener pause window after wake
- carry-over command flow so `아리아 오늘 일정 알려줘` can continue naturally

Effect:

- shorter delay after the wake phrase
- less need to repeat the command
- more assistant-like interaction instead of two totally separate phases

### 2. Wake-word detection quality

Goal:

- make wake detection less brittle
- allow common misrecognitions of `아리아`
- improve short wake-only phrase handling

Implemented:

- alias matching for common misheard forms
- normalized text matching
- fuzzy keyword scoring instead of simple exact inclusion only
- special handling for short wake-only phrases
- overlap/lead-in buffering so the beginning of the wake phrase is less likely to be clipped

Effect:

- better detection for `아리아`, `아리아야`, `야 아리아`
- more resilience when STT hears similar-sounding variants
- better reaction when the user only says the wake word

### 3. Noise filtering before STT

Goal:

- make STT more robust to weak voice and noisy recordings

Implemented:

- DC offset removal
- lightweight noise gating
- gentle normalization
- fade-in/fade-out on captured segments
- same kind of preprocessing applied both in main STT path and wake path

Effect:

- more stable transcription input
- less sensitivity to low-volume recordings
- fewer failures caused by inconsistent signal level

### 4. Wake-side speech vs noise discrimination

Goal:

- reject keyboard clicks, short impact noises, and other non-speech segments

Implemented:

- signal analysis using RMS, zero-crossing rate, spectral flatness, crest factor, and activity ratio
- rejection of very short or low-activity non-speech-like segments
- adaptive noise-floor tracking instead of a single fixed threshold

Effect:

- wake loop is less likely to overreact to keyboard or sharp environmental sounds
- better separation between voice-like and non-voice-like segments

### 5. Command transcription normalization

Goal:

- stabilize Korean time/alarm phrases after STT

Implemented:

- normalization of Korean number words
- conversion of phrases like `아홉시`, `열한시 반`, `두시간 뒤`
- cleanup of alarm-related common misrecognitions like `마쳐줘` -> `맞춰줘`
- normalized text is used for downstream rule handling and saved conversation history

Effect:

- alarm/time commands are handled more reliably
- local rule-based handlers get better structured input
- fewer failures from small STT wording differences

### 6. Better command recording behavior

Goal:

- avoid ending command capture too early

Implemented:

- command VAD only ends after actual speech has been observed
- adjusted silence logic to be more tolerant once speech has started

Effect:

- fewer cases where command recording ends before the user really speaks
- better handling of natural hesitation

### 7. TTS interruption groundwork

Goal:

- move closer to a smart-speaker-style interaction where the user can cut in while the assistant is speaking

Implemented:

- local TTS playback stop function
- barge-in watcher while TTS is playing
- stop TTS when speech is detected during playback
- restart command capture after interruption
- apply the same interruptible flow to both main answers and short noise-response prompts

Effect:

- reduced "assistant keeps talking over me" feeling
- closer to a natural voice assistant interaction model

## Files Most Relevant To This Phase

- `voice_assistant.py`
- `wake_word_listener.py`
- `local_stt.py`
- `local_tts.py`

Secondary configuration dependency:

- `config.py`

## What This Phase Is Not

This phase is not a full smart-speaker-grade voice stack.

It still does **not** fully provide:

- dedicated wake engine
- full DSP chain
- real acoustic echo cancellation
- streaming STT partial captions
- production-grade always-listening wake pipeline

## Why Commit Now Instead Of Waiting

Committing now is better because this phase tells a complete story:

- tuned wake-word responsiveness
- improved speech/noise discrimination
- normalized STT for domain commands
- introduced first-pass interruption support

If `wake engine + DSP` is added before committing, the history becomes harder to explain because:

- dependency changes and architecture changes get mixed with tuning work
- interview explanation becomes vague
- regression debugging becomes harder

## Suggested Commit Scope

Prefer committing only the files directly related to this voice milestone:

- `voice_assistant.py`
- `wake_word_listener.py`
- `local_stt.py`
- `local_tts.py`
- optionally `config.py` if the wake acknowledgement config is part of the change you want to keep
- this document

Avoid mixing these in the same commit:

- log files
- generated audio files
- unrelated web changes
- unrelated DB/bootstrap changes

## Suggested Commit Message

Example:

`feat: improve wake-word responsiveness, STT normalization, and TTS interruption`

Alternative split messages:

- `feat: tune wake-word detection and command carry-over`
- `feat: normalize Korean alarm/time STT input`
- `feat: add first-pass interruptible TTS behavior`

## Interview-Friendly Explanation

If asked what you improved, a concise answer could be:

> I focused on voice UX before replacing the voice stack. I improved wake-word responsiveness, made the wake listener more tolerant of real Korean misrecognitions, added lightweight audio cleanup, normalized Korean time/alarm phrases after STT, and implemented a first-pass barge-in flow so TTS can be interrupted by the user.

If asked why you did it in stages:

> I separated software-side tuning from platform-level upgrades. First I improved the existing pipeline so I could measure meaningful gains. Then I planned to move to a dedicated wake engine and DSP stack as a separate architectural milestone.

If asked what remains:

> The next major step is integrating a dedicated wake engine plus DSP, then moving toward streaming STT and stronger echo control to approach a smart-speaker-grade experience.

## Next Phase

Next phase should be a separate milestone:

### Phase 2 target

- dedicated wake engine
- DSP front-end
- stronger echo/noise handling
- possible streaming STT path

### Why Phase 2 deserves a separate commit series

- it changes dependencies
- it changes the architecture
- it changes how wake detection is explained
- it is easier to benchmark against the current tuned baseline

## Bottom Line

Yes, this is a good point to commit.

The current work is already large enough, coherent enough, and explainable enough to stand on its own.

Then `wake engine + DSP` should be the next clearly separated milestone.
