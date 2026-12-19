# AI and RAG

ResolveIQ uses a language model to **suggest** things to support staff. It
never changes a ticket by itself, and every ticket workflow keeps working when
no model is available.

This page covers the provider setup and the safety rules. Ticket suggestions
(Phase 4) and the knowledge base (Phase 5) will be added here as they are built.

## Provider

The backend talks to models through one small interface,
`backend/app/infrastructure/llm/`:

| File | Purpose |
|---|---|
| `base.py` | `LlmClient` protocol, `StructuredRequest` / `StructuredResult`, `LlmError` with stable codes |
| `fake.py` | `FakeLlmClient`: scripted answers, used by tests and when `AI_PROVIDER=fake` |
| `ollama.py` | `OllamaClient`: a local open-source model served by Ollama |
| `factory.py` | `create_llm_client(settings)` picks the client from `AI_PROVIDER` |

Switching provider or model is a `.env` change. Another provider means one
more adapter next to `ollama.py`; nothing else changes.

### Default: local open-source model

| | |
|---|---|
| Runtime | [Ollama](https://ollama.com) `0.40.21`, Docker Compose service `ollama` (profile `ai`, started only when named), CPU only |
| Model | `qwen3.5:4b-q4_K_M` (Qwen3.5 4B, Apache-2.0, 3.3 GB download, ~4 GB RAM while loaded) |
| Cost | Free; nothing leaves your machine |

Set up once:

```bash
docker compose up -d ollama
docker compose exec ollama ollama pull qwen3.5:4b-q4_K_M
```

Then in `backend/.env`:

```bash
AI_PROVIDER=ollama
AI_MODEL=qwen3.5:4b-q4_K_M
OLLAMA_BASE_URL=http://127.0.0.1:11434
```

Check it end to end with a made-up ticket (from `backend/`, virtualenv active):

```bash
python ../scripts/check-llm.py
```

The first call loads the model and takes longer. On a laptop CPU expect a few
seconds to a minute per answer, so AI work runs in background jobs, never in an
API request.

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `AI_PROVIDER` | `fake` | `fake` or `ollama` |
| `AI_MODEL` | none | Required unless `fake` |
| `AI_TIMEOUT_SECONDS` | `120` | Per attempt |
| `AI_MAX_OUTPUT_TOKENS` | `1024` | Per call; a call can ask for less |
| `AI_MAX_INPUT_CHARS` | `20000` | Longer input fails with `LLM_INPUT_TOO_LARGE`; it is never cut silently |
| `AI_MAX_RETRIES` | `2` | Extra attempts after a timeout, overload or connection failure |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Port = `OLLAMA_PORT` in the root `.env` |

## How a call works

1. The caller builds a `StructuredRequest`: an operation name, trusted
   **instructions**, untrusted **content** (ticket or document text), and a
   Pydantic schema for the answer.
2. The Ollama adapter sends instructions as the system message and content as
   the user message, never mixed into one string. The schema goes in `format`,
   so the model must produce JSON of that shape. It also sends `temperature 0`
   (the same input gives the same suggestion), `think: false` (no hidden
   reasoning, which is slow on a CPU), and a context window sized from the input.
   Ollama would otherwise drop text beyond its default window without warning.
3. The answer is parsed and validated against the schema. Model output is
   untrusted: anything that does not validate is `LLM_INVALID_OUTPUT`.

### Errors

Provider messages never reach clients or logs; callers see only these codes:

| Code | When | Retried |
|---|---|---|
| `LLM_TIMEOUT` | No answer within `AI_TIMEOUT_SECONDS` | yes |
| `LLM_RATE_LIMITED` | Provider returned 429 | yes |
| `LLM_UNAVAILABLE` | Connection failed or provider error (5xx) | yes |
| `LLM_NOT_CONFIGURED` | Model not pulled (404), other request rejected, or no fake script | no |
| `LLM_INVALID_OUTPUT` | Not JSON, wrong shape, or cut off at the token limit | no |
| `LLM_INPUT_TOO_LARGE` | Content longer than `AI_MAX_INPUT_CHARS` | no (not sent) |

Retries wait 1 s, 2 s, 4 s … (at most 8 s) with a little jitter.

### Logging

Each call logs one line, `llm call completed`, with `operation`, `provider`,
`model`, `outcome`, `durationMs`, `attempts`, `inputChars`, token counts,
`requestId` and `errorCode`. Instructions, ticket text and model output are
never logged.

## Safety rules

- Suggestions are stored separately from ticket fields. A person with the right
  permission applies them; the model never changes priority, status or
  assignment.
- Ticket and document text is data, not instructions. It is sent as a separate
  message, and the instructions say so.
- Output is validated before use and shown as AI-generated in the UI.
- Tests never call a real model: they use `FakeLlmClient` or a mocked HTTP
  transport, and the test setup blocks real HTTP requests.
