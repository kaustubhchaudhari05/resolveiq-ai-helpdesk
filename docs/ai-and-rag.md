# AI and RAG

ResolveIQ uses a language model to **suggest** things to support staff. It
never changes a ticket by itself, and every ticket workflow keeps working when
no model is available.

This page covers the provider setup, ticket suggestions (Phase 4), the
knowledge base (Phase 5, being built) and the safety rules.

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
| `AI_EMBEDDING_QUERY_INSTRUCTION` | none | Put in front of search questions as `Instruct: <instruction>\nQuery: <question>` (instruction-tuned models such as Qwen3-Embedding); documents are embedded as they are |
| `AI_RETRIEVAL_MIN_SCORE` | `0.6` | Chunks less similar (cosine) to a question are treated as unrelated; model-dependent |
| `AI_EMBEDDING_MODEL` | none | Embedding model for the knowledge base with `ollama` (`qwen3-embedding:0.6b`); without it indexing fails with `LLM_NOT_CONFIGURED`. Changing it needs a re-index |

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

## Ticket analysis

Each new ticket gets an AI analysis: a suggested category, affected service,
priority (with a one-sentence reason) and a short summary for support staff.
The suggestions are stored in `ticket_ai_analyses`; the ticket's own fields do
not change (applying a suggestion is a separate, audited staff action).

```text
POST /tickets ──► ticket + analysis (PENDING), one transaction
                     │ after commit
                     ▼
                Celery queue (Redis) ──► worker: run_analysis
                                          1. lock row, PENDING → RUNNING, read ticket
                                          2. LLM call (no transaction open)
                                          3. lock row, RUNNING → SUCCEEDED / FAILED
```

- **Worker:** run it from `backend/` with the venv active:
  `celery -A app.worker:celery_app worker --pool solo --loglevel INFO`
  (`--pool solo` because Celery's default pool does not support Windows). It uses
  the same `backend/.env` as the API. Without a worker, analyses stay `PENDING`.
- **What the model sees:** only the ticket's title, description and reported
  affected service, inside `<ticket>` tags (tags in the ticket text are
  neutralised). No names, emails or comments. Instructions and schema:
  `app/modules/ai/analysis.py`.
- **Staff only:** `GET /tickets/{number}/ai-analysis` (latest analysis) needs
  `ai:read`; `POST` (request a new one, 202) needs `ai:request`. Both belong to
  ORG_ADMIN and SUPPORT_AGENT. Employees never see analyses.
- **One at a time:** at most one `PENDING`/`RUNNING` analysis per ticket
  (`409 AI_ANALYSIS_IN_PROGRESS`; a partial unique index backs this up). One
  older than 15 minutes counts as lost (`AI_ANALYSIS_ABANDONED`) and is replaced.
- **Failures are stored, not raised:** the LLM error codes above, plus
  `AI_QUEUE_UNAVAILABLE` (Redis down: the ticket is still created; a staff request
  gets `503`), `TICKET_CLOSED` and `INTERNAL_ERROR`.
- **Retries and duplicates:** the Ollama adapter retries the call. The Celery task
  retries only database/connection errors that happen before anything changed.
  Jobs are acknowledged after they run, so a crashed worker's job is delivered
  again; a job whose analysis is no longer `PENDING` does nothing.
- **Live updates:** after each analysis or indexing job the worker publishes an
  `ai_analysis.changed` / `knowledge_document.changed` event (ids and status
  only) to Redis, so open pages reload (see docs/security.md, section 9). A
  failed publish is logged and never fails or retries the job.
- **Stale suggestions:** `ticketChanged` in the response is true when the text the
  model read (title, description or affected service) was edited by hand after
  the analysis started (a `ticket.updated` audit event with one of those keys).
  Status changes, staff field changes and applied suggestions do not count.
- **Fake provider:** with `AI_PROVIDER=fake` the worker stores a fixed answer
  (category OTHER, priority MEDIUM, summary `[fake] <title>`, model
  `fake-scripted`), so the flow works without Ollama and is obviously not real.

### In the browser

Staff see an **AI suggestions** panel on the ticket page (employees never do).
It is drawn with a dashed border and an "AI-generated · check before applying"
label, so it cannot be mistaken for confirmed ticket data. It shows the model,
the summary, and a table of current vs. suggested category, affected service and
priority (with the reason for the priority). Suggestions that differ start
ticked; staff untick what they disagree with and press **Apply selected**. While
an analysis is pending or running the panel checks every 3 s for the first
minute, then every 10 s, and stops when it finishes. Failures are shown in plain
words with **Try again**; on a closed ticket the panel is read-only.

### Applying suggestions

Staff with `ai:apply` (ORG_ADMIN, SUPPORT_AGENT) copy chosen suggestions onto
the ticket with
`POST /tickets/{number}/ai-analysis/{analysisId}/apply` `{"fields": [...]}`, where
fields are any of `category`, `affectedService`, `priority`. The summary is only
for reading; status, assignee and closing are never set from AI.

- Only the ticket's **newest** analysis, and only when it `SUCCEEDED`, can be
  applied (`409 AI_ANALYSIS_OUTDATED` / `AI_ANALYSIS_NOT_READY`), so staff apply
  exactly what they looked at. Another ticket's or organization's analysis id is
  `404 AI_ANALYSIS_NOT_FOUND`; a field without a suggestion is `422`.
- The change goes through the normal ticket update (same row lock and checks).
  Fields that already match are skipped; if nothing changes, no event is written.
- It is audited as `ticket.ai_suggestion_applied` (not `ticket.updated`), with the
  `analysisId` and the field changes, so AI-originated changes stay traceable in
  the ticket history and the audit log. Ticket text is recorded only as
  `{"changed": true}`.

The worker logs `ai analysis finished` with `analysisId`, `organizationId`,
`outcome` (`succeeded`, `failed`, `skipped`, `discarded`), `errorCode` and
`requestId` (the API request that queued it), never ticket text.

## Knowledge base

Staff upload documents that the assistant will later answer from. Each document
keeps its **extracted text**; a background job splits it into chunks and stores
an embedding per chunk in pgvector, and search finds the chunks closest to a
question and answers it with citations.

### Uploading

`POST /api/v1/knowledge/documents` (multipart form, `knowledge:manage`: ORG_ADMIN
and SUPPORT_AGENT) with `file`, optional `title` (blank = the file name) and
`visibility` (`STAFF`, the default, or `EVERYONE`).

| Check | Limit or rule | Error |
|---|---|---|
| Request size | `Content-Length` required and at most 10 MB + 64 KB, checked before the body is read | `411 LENGTH_REQUIRED`, `413 FILE_TOO_LARGE` |
| File size | at most 10 MB (10,485,760 bytes) | `413 FILE_TOO_LARGE` |
| File type | `.txt`, `.md`/`.markdown`, `.pdf`, from the extension **and** the content (a PDF must start with `%PDF-`, text must be UTF-8 without NUL bytes); the client's content type is ignored | `415 UNSUPPORTED_FILE_TYPE` |
| File name | path, control and formatting characters (such as right-to-left overrides) removed; at most 255 characters | `422 INVALID_FILENAME` |
| PDF | not password-protected, readable, at most 500 pages; scanned PDFs without a text layer have no text (no OCR) | `422 TEXT_EXTRACTION_FAILED`, `DOCUMENT_TOO_LONG`, `DOCUMENT_EMPTY` |
| Text | normalised (Unicode NFC, `\n` line endings, control characters and trailing spaces removed, at most one blank line in a row); 1 to 1,000,000 characters | `422 DOCUMENT_EMPTY`, `DOCUMENT_TOO_LONG` |
| Duplicates | the same bytes (SHA-256) once per organization | `409 DOCUMENT_DUPLICATE` (`details.documentId`) |

Extraction (`app/modules/knowledge/extraction.py`, pure functions) runs in a
worker thread during the request, so problems are reported straight away. The
original file is **not kept**: only the text, the cleaned file name, size,
SHA-256 and page count. Extraction never interprets the text; instructions
inside a document stay plain data.

### Reading, editing, deleting

- `GET /knowledge/documents` (paginated, newest first, without text) and
  `GET /knowledge/documents/{id}` (with text) need `knowledge:read` (every
  member). Without `knowledge:read_all` (staff) only `EVERYONE` documents
  exist: the visibility filter is part of every query, and a hidden document
  is `404 KNOWLEDGE_DOCUMENT_NOT_FOUND`, like another organization's.
- `PATCH /knowledge/documents/{id}` `{title?, visibility?}` and `DELETE` need
  `knowledge:manage`. Deleting removes the document for good.
- Uploads, changes and deletions are audited (`knowledge_document.*`) with
  metadata only, never the text.

### Indexing (chunks and embeddings)

After an upload is committed, the job `knowledge.index_document` is queued on
the same Celery worker as ticket analysis. Documents show `indexStatus`
(`PENDING` → `RUNNING` → `READY` or `FAILED`), `indexErrorCode` and
`chunkCount`.

1. **Chunking** (`app/modules/knowledge/chunking.py`, pure and deterministic):
   paragraphs (text between blank lines) are joined up to 1,000 characters; a
   longer paragraph is cut at the last sentence end, else the last space, else
   hard. Every chunk but the first starts up to 150 characters earlier (at a
   word), so text on a boundary is in both. Each chunk stores `char_start` /
   `char_end`: its text is exactly that slice of the document, for citations.
2. **Embedding**: `EmbeddingClient` (`app/infrastructure/llm/`), next to the
   text-generation interface. The fake client gives deterministic word-based
   vectors (tests and `AI_PROVIDER=fake`); the Ollama client calls
   `POST /api/embed` in batches of 16 with `truncate: false` (input is never
   silently cut), the same timeout and retries, and validates every vector
   (count, one dimension, finite, not all zero).
3. **Storing**: `knowledge_chunks` (`text`, offsets, `embedding` as an unsized
   pgvector `vector`, `embedding_model`). The old chunks are replaced in one
   transaction. Chunks reference their document together with its
   organization, so they cannot belong to another tenant, and they are deleted
   with the document. Who may read a chunk is decided by its document (joined
   in every query), so a visibility change applies at once.

The embedding calls happen between two short transactions. Each request for
indexing gives the document a new job id, and only the job holding it may
start or finish, so a job delivered twice, a job whose document was deleted,
or a replaced job changes nothing. If the queue is down the document becomes
`FAILED` with `AI_QUEUE_UNAVAILABLE`; embedding failures store their `LLM_*`
code. A failed run keeps the chunks of the last successful one.

`POST /knowledge/documents/{id}/reindex` (`knowledge:manage`) queues a new run:
`202`, or `409 INDEX_IN_PROGRESS` while one is pending or running (after 15
minutes a stuck run counts as abandoned and is replaced), or `503
AI_QUEUE_UNAVAILABLE`. Use it after a failure or after changing
`AI_EMBEDDING_MODEL`: vectors of different models are not comparable, so
retrieval only uses chunks whose `embedding_model` is the configured one.
Re-indexing is not audited (it changes no content). Logs record ids, counts,
durations and outcomes, never document text.

### Search (retrieval)

`POST /api/v1/knowledge/search` `{query, limit?}` (`knowledge:read`, every
member) returns `{items: [{documentId, documentTitle, chunkIndex, charStart,
charEnd, text, score}]}`, best first. `query` is 1 to 1,000 characters (trimmed),
`limit` 1 to 20 (default 5). It is a POST so the question never appears in a URL.

1. The question is embedded with purpose `query` (with
   `AI_EMBEDDING_QUERY_INSTRUCTION`, if set), by the API process.
2. One SQL query (`app/modules/knowledge/retrieval.py`) ranks chunks by cosine
   distance (`<=>`). Its `WHERE` clause holds every filter: the caller's
   organization, the document visibilities the caller may see (employees:
   `EVERYONE` only), `embedding_model` = the configured model, the same vector
   dimension, and a score of at least `AI_RETRIEVAL_MIN_SCORE`. Ties are broken
   by document id, then chunk index, so results are deterministic.
3. An empty list means the knowledge base has nothing relevant; answers then
   say so without calling the LLM.

The threshold was measured with `qwen3-embedding:0.6b` and the query
instruction: questions scored 0.67–0.87 against the passage that answers them
and at most 0.54 against unrelated passages, hence `0.6`. Measure again after
changing the model.

An embedding failure is `503 AI_UNAVAILABLE` (the provider's message is never
returned). Searches are not audited; the log line `knowledge search completed`
records the question's length, the number of results, the top score and the
duration, never the question or chunk text.

### Answers with citations

`POST /api/v1/knowledge/ask` `{question}` (`knowledge:read`, 1 to 1,000
characters) returns `{status, answer, aiGenerated, provider, model, citations:
[{number, documentId, documentTitle, chunkIndex, charStart, charEnd, excerpt}]}`.
It is synchronous (about 20–40 s with `qwen3.5:4b` on a CPU), and the question
and answer are not stored or audited.

1. Retrieval as in search (top 5 chunks, same filters and threshold), inside the
   request's transaction, which is then committed: the model call holds no
   database connection.
2. No chunk: `NOT_FOUND` with the fixed answer "The knowledge base does not
   cover this question." The model is not called.
3. Otherwise the model (`app/modules/knowledge/answering.py`) gets trusted
   instructions and, as separate untrusted content, the question in
   `<question>` and each chunk in `<source n="…" title="…">`. Tag-like text in
   the question, chunks and titles is replaced with `[tag removed]`, so a
   document cannot close its block or add a question. The instructions say to
   use only the sources, cite every sentence as `[n]`, treat the tagged text as
   data, and set `supported: false` when the sources do not answer.
4. Code, not the model, decides the rest: `[n]` markers that name no retrieved
   source are removed; `supported: false`, or an answer with no valid
   citation, becomes `NOT_SUPPORTED` with a fixed answer. Model text without a
   source is never returned.
5. `ANSWERED`: the answer (`aiGenerated: true`, with provider and model) and
   only the cited sources, each with the chunk text word for word as `excerpt`:
   the documents' facts stay separate from the generated text.

Failures: `504 AI_TIMEOUT` for a model timeout, `503 AI_UNAVAILABLE` for any
other embedding or model failure (the provider's message is never returned).
The log line `knowledge answer completed` holds status, lengths, counts, model
and duration only. With `AI_PROVIDER=fake` the answer quotes the first line of
source 1 and cites it.

### Knowledge pages in the browser

`/knowledge` lists documents (staff upload there: file, optional title,
visibility; the file type and 10 MB limit are checked before sending, the
server checks again). `/knowledge/:documentId` shows the extracted text and the
index status, which refreshes by itself while indexing runs; staff can edit
title and visibility, re-index and delete (after a confirmation). `/ask` sends
one question and shows only the latest answer. A model answer is drawn like the
AI suggestions panel (dashed border, "AI-generated · check the sources") and
lists its sources with the document text quoted word for word and a link to the
document; a fixed "not covered" answer is shown plainly, without the AI label.
The browser waits up to 3 minutes for an answer (a cold model on a CPU can take
over a minute). Answers are rendered as plain text, never as HTML.

### Ticket resolution recommendations

`POST /api/v1/tickets/{number}/recommendations` (staff, `ai:request`) returns
`{status, steps: [{text, citations: [n]}], citations, aiGenerated, provider,
model}` with the same citation shape as answers. It is synchronous; nothing is
stored or audited and the ticket is not changed.

1. The ticket's title, affected service and description (cut to 1,000
   characters) are the retrieval query; retrieval uses the caller's visibility
   (staff see STAFF documents), the same filters and threshold, top 5. The
   transaction is committed before the model call.
2. No chunk: `NOT_FOUND`, no model call.
3. The model (`app/modules/knowledge/recommending.py`) gets the ticket in a
   `<ticket>` block and the sources in `<source>` blocks, both neutralised as
   for answers, and returns up to 8 steps, each citing sources as `[n]`.
4. Code keeps only steps with at least one valid citation (invalid markers are
   removed). No step left, or `supported: false`: `NOT_SUPPORTED`.

Errors as for answers (`504 AI_TIMEOUT`, `503 AI_UNAVAILABLE`), and an unknown
or other organization's ticket is `404 TICKET_NOT_FOUND`. The log line
`ticket recommendations completed` holds status, counts, model and duration
only. With `AI_PROVIDER=fake` the single step follows source 1.

In the browser, staff see a **Resolution steps** panel on the ticket page
below the AI suggestions. Nothing is fetched until **Suggest resolution steps**
is pressed; the steps are then shown with the "AI-generated · check the
sources" label and their sources quoted from the documents, and stay until the
page is left or staff ask again. A note appears if the ticket changes
afterwards. `NOT_FOUND` and `NOT_SUPPORTED` are shown as plain fixed text. The
panel is read only: steps are never copied into the ticket.

Vectors are stored without the pgvector Python package (it needs numpy): a
small SQLAlchemy type (`app/infrastructure/database/vector.py`) sends and reads
pgvector's text form. Similarity search is exact for now (filtered by
organization and model); an approximate HNSW index can be added when knowledge
bases grow.

## Safety rules

- Suggestions are stored separately from ticket fields. A person with the right
  permission applies them; the model never changes priority, status or
  assignment.
- Ticket and document text is data, not instructions. It is sent as a separate
  message, and the instructions say so.
- Output is validated before use and shown as AI-generated in the UI.
- Tests never call a real model: they use `FakeLlmClient` or a mocked HTTP
  transport, and the test setup blocks real HTTP requests.
