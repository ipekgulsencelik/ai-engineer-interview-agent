# Voice interview (Phase 5)

> Talk to the interviewer instead of typing. Text stays the default and the
> fallback (decision 16).

## What it does

In the Interview page, a **🎙️ Voice mode** toggle (off by default) adds three things:

1. **The question is read aloud.** It autoplays once per question.
2. **The answer is recorded** in the browser (`st.audio_input`).
3. **The recording is transcribed into the answer box.** The candidate checks
   or edits the text, then submits it like a typed answer.

Grading, levels, ownership, history and spaced repetition all see the same
text answer. Voice adds no second grading path.

Every failure leaves the text box working: no microphone, provider down,
quota exhausted, or voice disabled on the server. The toggle only appears
when the API reports voice as enabled, and each half (listening, speaking)
appears only when it has a working provider.

## Delivery feedback (fluency)

Every transcription also returns `fluency`, which is shown under the
recorder and summed up in a "Delivery (voice answers)" section in the
interview summary (`src/application/services/fluency.py`):

| Metric | How it is measured |
| --- | --- |
| Pace (words/min) | Words between the first and the last word, so silence before starting and after finishing does not count. 120–160 is comfortable; tips appear below 110 and above 170. |
| Pauses | Silences of ≥ 0.7 s between words; long pauses are ≥ 2 s, and the longest is reported. |
| Filler words | English (um, uh, like, you know, I mean, basically…) or Turkish (ıı, şey, yani, hani, işte…) per 100 words. Phrases are matched as phrases. Tips appear above 3 and 6 per 100 words. |

- **Word timings** come from faster-whisper (`word_timestamps=True`) and
  Groq (`timestamp_granularities=["word"]`). Without timings, pauses are
  unknown and the pace is approximate (it uses the whole audio length,
  shown as `~`).
- **Fillers are kept.** Whisper tends to drop disfluencies, so English
  transcriptions use a short prompt written with fillers, a known way to
  keep "um" and "uh" in the transcript.
- **Feedback only.** Delivery never changes the technical score. The rubric
  grades what was said, from the transcript, exactly as for a typed answer.
- **Not saved.** Delivery data lives in the browser session only, like the
  recording. Answers shorter than 8 words get no pace or ratio.

## Providers (decision 17)

| | Primary | Fallback |
| --- | --- | --- |
| Speech-to-text | `faster-whisper` (local, CPU int8) | Groq Whisper (`whisper-large-v3-turbo`) |
| Text-to-speech | ElevenLabs (`eleven_multilingual_v2`) | `piper` (offline voice model) |

- **Fallback order.** Providers are tried in the order of `STT_PROVIDERS` and
  `TTS_PROVIDERS`. A runtime failure (quota, network, unreadable audio) moves
  on to the next provider.
- **Unusable providers are skipped at startup.** A provider without its key,
  package or model file never enters the chain.
- **Optional packages.** The local packages are in `requirements-voice.txt`
  (`uv pip install -r requirements-voice.txt`), and the core `uv.lock` is
  unchanged.
- **Nothing loads when voice is off.** With `VOICE_ENABLED=false`, no speech
  package or model is imported.

## Configuration

```text
VOICE_ENABLED=true
STT_PROVIDERS=faster_whisper,groq_whisper
FASTER_WHISPER_MODEL=base            # tiny | base | small | ...
GROQ_API_KEY=...                     # also enables the Groq fallback
GROQ_WHISPER_MODEL=whisper-large-v3-turbo
TTS_PROVIDERS=elevenlabs,piper
ELEVENLABS_API_KEY=...
ELEVENLABS_VOICE_ID=...              # a professional, neutral interviewer voice
ELEVENLABS_MODEL=eleven_multilingual_v2
PIPER_MODEL_PATH=models/piper/en_US-lessac-medium.onnx
VOICE_CACHE_DIR=data/app/voice-cache
```

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/voice/status` | `enabled`, `speech_to_text`, `text_to_speech`: what the UI may offer |
| `POST /api/v1/voice/transcriptions` | multipart `audio` (+ optional `language`: `en`, `tr`) → `{text, provider, duration_seconds, language}` |
| `GET /api/v1/voice/questions/{question_id}/speech` | the bank question as `audio/mpeg` or `audio/wav` |

Errors:

| Status | Meaning |
| --- | --- |
| `404` | voice disabled, or unknown question |
| `413` | audio over the size limit |
| `415` | not audio |
| `422` | no speech recognized, or unsupported language |
| `503` | no working provider; the UI falls back to text |

## Privacy and security

- **Audio is not stored.** The recording is read into memory, transcribed
  and discarded. Only the transcript the candidate submits becomes part of
  the interview. Storing recordings is a separate opt-in for a later
  increment: consent, owner binding, and deletion after 30 days with the
  existing retention job (decision 17).
- **Same boundary as other candidate data (CV).**
  - Authentication runs before the body is read.
  - The HTTP body is spooled and capped at **11 MiB**; the audio file
    itself is capped at **10 MiB** (about 5 minutes of 16 kHz WAV).
  - The format is checked from magic bytes (WAV, WebM, Ogg, MP3, M4A), not
    from the client's content type.
  - Transcripts are capped at 8,000 characters, the same as a typed answer.
- **Admission quotas.** With `CANDIDATE_ADMISSION_ENABLED=true`, both voice
  workloads are rate-limited:

  | Workload | Per user concurrent | Per tenant concurrent | Per user/hour | Per tenant/hour |
  |---|---:|---:|---:|---:|
  | Transcription | 2 | 8 | 60 | 300 |
  | Question speech | 4 | 16 | 120 | 600 |

- **Production keeps denying `/api/v1/voice/*`.** This matches CV upload:
  local Whisper is CPU-heavy decoding of untrusted media and needs an
  isolated worker with hard CPU, memory and time limits before public use.
  Voice is a demo and staging feature for now.
- **Text-to-speech only reads bank questions.** It never takes arbitrary
  text, so the endpoint cannot be used to spend the TTS quota on other
  content. Synthesized audio is cached on disk (keyed by provider, voice,
  model and question text). That cache holds no candidate data and is safe
  to delete.

## Not in this increment

- Recording storage with consent and 30-day deletion.
- Keeping delivery metrics with the interview (they are per browser
  session today).
- Streaming STT → LLM → TTS for lower latency.
- An isolated, deadline-limited transcription worker, the prerequisite for
  production exposure.
