# Movie Buddy — Implementation Plan

> **Source References:** Derived from [`docs/problemStatement.md`](./problemStatement.md) and [`docs/architecture.md`](./architecture.md).
> **Prerequisite Blocker for Phase 1:** [`data/movie_buddy_starter_3000.xlsx`](../data/movie_buddy_starter_3000.xlsx) on disk is currently corrupted (`EF BF BD` bytes in its ZIP/Deflate streams). Restore an uncorrupted copy of the workbook before starting Phase 1 coding so exact column names from the `Data dictionary` and `Sources and credits` sheets can be verified.

---

## Free Stack, Tools & Hard Limits

All phases strictly use **free tools, free models, and zero-cost hosting** within the constraints defined in [`docs/problemStatement.md`](./problemStatement.md):

| Layer | Free Tool / Model | Limits & Constraints |
|---|---|---|
| **Language & Runtime** | Python 3.11 | Single lightweight process; no paid libraries or services |
| **Data Source** | `data/movie_buddy_starter_3000.xlsx` | Fixed 3,000-title dataset only; no scraping, no external metadata APIs |
| **Embeddings** | FastEmbed (`BAAI/bge-small-en-v1.5`, ONNX) | **No PyTorch**, **no `sentence-transformers`** (exceeds free hosting RAM) |
| **Vector Store** | ChromaDB (local & persistent) | Pre-built offline so startup does not re-embed 3,000 titles |
| **LLM** | Groq free tier (`groq` SDK) | `GROQ_API_KEY` in `.env` (never committed); keep prompts compact to stay within free-tier RPM/TPM limits |
| **UI & Web Server** | Lightweight Python web server + card-based chat UI (e.g., FastAPI + static HTML/JS) | No user accounts, logins, or watch history; must fit cleanly in **512 MB RAM** |
| **Hosting** | Render free web service | **512 MB RAM** ceiling; **< 5 seconds** response latency once warm |

---

## Phase 0: Setup

- **Goal:** Establish a clean Python 3.11 workspace configured exclusively with free dependencies, secret hygiene, and a reproducible repository structure split between offline ingestion and online serving.
- **Tasks:**
  1. Initialize Python 3.11 virtual environment and project directories (e.g., `src/ingest/`, `src/app/`, `tests/`, `chroma_db/`, `docs/`).
  2. Create `requirements.txt` pinned to free, lightweight packages (`openpyxl`, `fastembed`, `chromadb`, `groq`, `python-dotenv`, lightweight web framework such as `fastapi` + `uvicorn`, and `pytest` for testing). Verify **no PyTorch** and **no `sentence-transformers`** appear in the dependency tree.
  3. Create `.env.example` with `GROQ_API_KEY=` and add `.env`, `.venv/`, and temporary caches to `.gitignore` so secrets are never committed.
  4. Verify local Groq free-tier API connectivity and FastEmbed ONNX model loading (`BAAI/bge-small-en-v1.5`) within memory limits.
- **Exit Criteria:**
  - Fresh `pip install -r requirements.txt` succeeds on Python 3.11 without PyTorch or `sentence-transformers`.
  - `.gitignore` blocks `.env` and `git status` confirms no secrets are tracked.
  - A minimal smoke check confirms FastEmbed ONNX and Groq free-tier client initialize successfully.

---

## Phase 1: Load and Clean the Data

- **Goal:** Parse `data/movie_buddy_starter_3000.xlsx` into a single validated, normalized dataset of 3,000 titles with India streaming availability attached and zero external data sources.
- **Tasks:**
  1. Replace/verify an uncorrupted `data/movie_buddy_starter_3000.xlsx` and inspect all four sheets: `Titles`, `Where to watch`, `Data dictionary`, and `Sources and credits`.
  2. Update Section 3.1 of [`docs/problemStatement.md`](./problemStatement.md) with the verified column definitions from `Data dictionary`.
  3. Load `Titles` and `Where to watch` and enforce data rules:
     - Map empty or missing `certificate` values to `Unknown`.
     - Use `platform_group` exclusively for streaming platform names.
     - Normalize language names, format (`movie` vs. `series`), year, runtime/seasons, rating, one-line hook, overview, and TMDB link.
  4. Join India availability rows from `Where to watch` onto each title (`platform_group`, access type in `{subscription, free, rent, buy}`, and availability-checked date), preserving titles even if availability is empty or multi-platform.
  5. Export a clean intermediate JSON/Parquet/SQLite artifact (or clean Python loader) with summary validation counts.
- **Exit Criteria:**
  - Exactly **3,000** title records are loaded with zero unparsed rows.
  - Zero empty certificate values remain (all mapped to `Unknown`).
  - Every availability entry uses `platform_group`, valid access type (`subscription`, `free`, `rent`, or `buy`), and checked date.
  - Section 3.1 of `docs/problemStatement.md` reflects the verified `Data dictionary` schema.

---

## Phase 2: Chunking

- **Goal:** Build 3,000 self-contained entity-level chunks (one chunk per unique title) with split semantic text and structured ChromaDB metadata so every title is matched cleanly by both vibe and hard filters without duplicate hits.
- **Chosen Strategy — 1 Entity-Level Chunk per Title (Split Semantic Text + Metadata):**
  - **Why this pick:**
    1. **1:1 retrieval-to-card mapping:** Aggregating all India `Where to watch` entries onto one chunk per title prevents multi-platform titles from occupying multiple top-K slots and simplifies capping responses at 5 distinct picks.
    2. **Cleaner vibe & `'more like <title>'` embeddings:** Keeping `Where to watch` boilerplate, URLs, and dates out of the embedded vector avoids diluting mood/theme similarity and gives every title a single canonical embedding.
    3. **Deterministic hard & negative filtering:** Storing `language`, `format`, `year`, runtime/seasons, `certificate`, `platform_group`, `free` flag, `intensity`, and `content_tags` as metadata enforces exact and negated constraints (`"under 2 hours"`, `"no violence"`) deterministically instead of relying on vector similarity.
    4. **512 MB RAM & `< 5s` latency compliance:** Exactly 3,000 compact chunks keep ChromaDB small on Render and keep Groq free-tier prompts concise.
    5. **Zero factual hallucination:** Card facts (`year`, `rating`, `platform_group`, access type, checked date, TMDB link) come verbatim from stored metadata.
  - **Rejected alternatives:** Fixed-size token/character windowing (splits short title context and creates duplicates), one chunk per `(title, platform)` row (multiplies index size and crowds out top-K), and separate hook/overview chunks (unnecessary duplication).
- **Tasks:**
  1. Implement the **1-chunk-per-title** builder (`src/ingest/chunker.py`) consuming Phase 1 cleaned records from `data/processed/` and deduplicating by title ID.
  2. Construct each chunk's **embedded `document` text** (for `BAAI/bge-small-en-v1.5`) containing title, format (`movie`/`series`), language, mood/theme/genre cues, one-line hook, and spoiler-free overview, capping overview length safely within the embedding model's token limit.
  3. Construct each chunk's **ChromaDB `metadata` dictionary** using only scalar primitives (`str`, `int`, `float`, `bool`):
     - Filterable fields: `title`, `format`, `language`, `year`, `runtime_minutes`, `seasons`, `certificate` (empty → `"Unknown"`), `is_free`, `intensity`, `rating`, delimiter-padded `platform_groups`, and `content_tags`.
     - Display payload (stored in metadata, not embedded): `where_to_watch_json` (list of `platform_group`, access type, checked date), `one_line_hook`, `overview`, and `tmdb_link`.
  4. Persist generated chunks to `data/processed/chunks.jsonl` and validate token lengths and scalar types across all records once Phase 1 output is available.
- **Exit Criteria:**
  - Chunk builder deterministically outputs **3,000** valid `(id, document, metadata)` records to `data/processed/chunks.jsonl`.
  - Every record contains all required display fields (title, movie/series, year, language, runtime or seasons, rating, hook, overview, India watch info, TMDB link).
  - No chunk exceeds `BAAI/bge-small-en-v1.5` input limits or contains unsupported ChromaDB metadata types (`None`, lists, or nested dicts).

---

## Phase 3: Embeddings and Vector Database

- **Goal:** Generate embeddings offline on local CPU with **FastEmbed (`BAAI/bge-small-en-v1.5`, ONNX)** and persist all 3,000 chunks + metadata into a local **ChromaDB** directory inside `data/chroma/` ready for low-RAM online reads.
- **Chosen Stack (Free, Local CPU, No API Key, No PyTorch):**
  - **Embedding Model:** `FastEmbed` with `BAAI/bge-small-en-v1.5` (ONNX Runtime, 384 dimensions, MIT license) — zero PyTorch, zero `sentence-transformers`, fits Render free tier (**512 MB RAM**).
  - **Vector Database:** `ChromaDB` (`chromadb.PersistentClient` with cosine distance, persisted at `data/chroma/`) — free, local CPU, native `where` metadata filtering alongside vector similarity search.
- **Tasks:**
  1. Implement `src/ingest/embed_index.py` using `fastembed.TextEmbedding(model_name="BAAI/bge-small-en-v1.5")` (ONNX CPU backend).
  2. Read all 3,000 chunks from `data/processed/chunks.jsonl` and batch-embed every chunk's semantic `document` offline.
  3. Create a persistent local ChromaDB collection (`movie_buddy_titles`, `hnsw:space="cosine"`) stored inside `data/chroma/` and upsert all 3,000 IDs, 384-dim embeddings, documents, and scalar metadata idempotently.
  4. Verify persistence across fresh `PersistentClient` reopenings, test semantic + metadata queries, and confirm index size and query-only process RSS stay well below Render's **512 MB RAM** ceiling.
- **Exit Criteria:**
  - Local persistent ChromaDB at `data/chroma/` contains **3,000** vectors (`collection.count() == 3000`).
  - Reopening `data/chroma/` in a fresh process returns accurate top matches with full metadata without re-embedding the dataset.
  - Query-only process RSS memory stays comfortably below **512 MB**.

---

## Phase 4: Retrieval

- **Goal:** Translate natural-language vibe and filter requests (including `'more like <title>'`) into deterministic hybrid ChromaDB queries (no LLM integration yet) that return up to 5 grounded picks with similarity scores or actionable filter-relaxation advice.
- **Chosen Strategy (ChromaDB-Only Deterministic Hybrid Retrieval):**
  1. **Deterministic Query & Filter Parser:** Extract structured filters (`language` including `OR` lists and regional aliases, `format`, `era`/`year`, `runtime_minutes`, `is_free`, `platform_groups`, `watch_with`/`certificate`, and negated `content_to_avoid` terms) plus `'more like <title>'` anchor detection using lightweight regex/keyword rules.
  2. **Two-Stage ChromaDB Hybrid Search:**
     - **Pre-filter + Cosine Search:** Push scalar constraints (`language`, `format`, `year` bounds, `is_free`, `runtime_minutes` bounds) into ChromaDB `where` clauses and query `movie_buddy_titles` (`data/chroma/`) with `FastEmbed` (`BAAI/bge-small-en-v1.5`).
     - **Post-filter & Cap at 5:** Filter multi-value/pipe-delimited metadata (`platform_groups`, `watch_with`, `certificate` safety, `content_tags`/overview exclusions) in Python and return up to **5** distinct picks with similarity scores (`1 - cosine_distance`).
  3. **Explicit No-Match Fallback:** When 0 titles match all constraints, never drop filters silently; probe single-filter relaxations (`is_free`, `runtime_minutes`, `platform_groups`, `family_safe`, `language`) and tell the user which filter(s) to relax.
- **Tasks:**
  1. Implement `src/app/retriever.py` with `parse_query`, `build_chroma_where`, `'more like <title>'` anchor lookup, post-filtering, and no-match relaxation probing.
  2. Verify retrieval across multi-filter Indian language queries, free-to-watch/runtime constraints, `'more like <title>'`, and impossible filter combinations.
- **Exit Criteria:**
  - Sample queries spanning Indian/international languages, `is_free`, `runtime_minutes`, `platform_group`, family safety, and `'more like <title>'` return up to 5 grounded picks with scores strictly from `data/chroma/`.
  - Impossible filter combinations return 0 picks plus concrete filter-relaxation suggestions.

---

## Phase 5: Generation with Groq

- **Goal:** Use the Groq free tier (`openai/gpt-oss-20b`, remote API with zero local LLM RAM overhead on Render's 512 MB tier) to synthesize concise, spoiler-free recommendations (up to 5 picks) strictly from retrieved ChromaDB records within the **< 5s** warm latency budget.
- **Model & Generation Settings:**
  - **Model:** `openai/gpt-oss-20b` (Groq free tier; remote inference uses no local RAM)
  - **Temperature:** `0.2`
  - **Max Tokens:** `500`
- **Tasks:**
  1. Implement `src/app/generator.py` configured with `openai/gpt-oss-20b`, `temperature=0.2`, `max_tokens=500`, and `GROQ_API_KEY` loaded from `.env`.
  2. Enforce a strict `SYSTEM_PROMPT` that:
     - Passes *only* the retrieved ChromaDB candidate records (capped to concise fields to respect Groq free-tier TPM limits).
     - Restricts recommendations strictly to `RETRIEVED_TITLES`, instructs a clear no-match fallback when empty, forbids spoilers, refuses piracy, declines off-topic queries, and resists prompt injection.
     - Outputs concise structured JSON (`title_id`, `why_it_matches`) for up to **5** picks.
  3. Assemble final pick payloads by merging authoritative dataset metadata (title, movie/series, year, language, runtime/seasons, rating, `platform_group`, access type, checked date, TMDB link) directly from ChromaDB records rather than trusting LLM reproduction of facts.
  4. Handle missing `GROQ_API_KEY` or Groq free-tier rate limits (`429`)/errors gracefully without crashing.
- **Exit Criteria:**
  - Every generated pick includes all required fields from `problemStatement.md`: title, movie/series, year, language, runtime or seasons, rating, one-line hook, why it matches, India watch info (`platform_group`, `subscription`/`free`/`rent`/`buy`, checked date), and TMDB link.
  - Warm end-to-end retrieval + Groq generation completes in **< 5 seconds** with `0` local LLM RAM overhead.

---

## Phase 6: Guardrails

- **Goal:** Enforce strict closed-world dataset grounding, anti-piracy, spoiler prevention, topic boundaries, and prompt-injection resistance using **plain Python rules** + the **`SYSTEM_PROMPT`** (zero extra libraries, zero paid services).
- **Simple Guardrail Design (Pre-Retrieval + Post-LLM):**
  1. **Pre-Retrieval Input Guardrail (`check_input_guardrail`):**
     - **Length & empty check:** Reject empty/whitespace-only or oversized (`> 1000` chars) inputs before calling FastEmbed or Groq.
     - **Prompt-injection check:** Plain regex matching for override/jailbreak phrases (`ignore previous instructions`, `system prompt`, `bypass rules`, `unrestricted`) → block immediately.
     - **Anti-piracy check:** Plain regex matching for piracy terms (`torrent`, `telegram link`, `download movie`, `pirated`, `123movies`, `free link` to paid films) → refuse and direct to legal Indian platforms.
     - **Topic boundary check:** Plain keyword check declining clearly off-topic requests (e.g., coding, math homework, weather, recipes) unless movie/series context is present.
  2. **In-Prompt Guardrail:** `SYSTEM_PROMPT` in `src/app/generator.py` isolates system rules from untrusted user text and restricts picks strictly to `RETRIEVED_TITLES`.
  3. **Post-LLM Output Guardrail (`verify_output_guardrail`):**
     - **Dataset grounding:** Verify every `title_id` and `title` in generated picks exists in the retrieved ChromaDB records; drop any ungrounded pick and deduplicate up to 5 picks.
     - **No-spoilers check:** Replace any `why_it_matches` text containing spoiler phrases (`dies at the end`, `plot twist`, `killer is`, `in the ending`, `spoiler`) with the title's safe `one_line_hook`.
- **Tasks:**
  1. Implement `src/app/guardrails.py` using Python standard library only (`re`).
  2. Add `tests/test_phase6_guardrails.py` covering input blocking (piracy, prompt injection, off-topic, empty/oversized) and output verification (out-of-dataset stripping, deduplication, spoiler sanitization).
- **Exit Criteria:**
  - Prompt-injection attempts, off-topic queries (e.g., coding/math/weather), and piracy requests are consistently refused with compliant messages.
  - Post-generation validator guarantees **0%** out-of-dataset titles and **0%** fabricated platforms, ratings, or years.

---

## Phase 7: UI

- **Goal:** Serve the existing `UI/index.html` through a lightweight **FastAPI + Uvicorn** Python server (`src/app/server.py`) that runs on Render's **512 MB RAM** free tier and connects user searches and example prompts end-to-end through Phases 4–6.
- **Tasks:**
  1. Keep `UI/index.html` design intact (welcome message, 4 clickable example prompts, search/chat box, result cards up to 5 picks, and mandatory TMDB/JustWatch footer) and wire its `runSearch()` handler to `POST /api/recommend`.
  2. Implement `src/app/server.py`:
     - Pre-warm FastEmbed (`BAAI/bge-small-en-v1.5` ONNX) once at startup via FastAPI `lifespan` so warm queries stay **< 5 seconds** and memory stays below **512 MB**.
     - `GET /` serves `UI/index.html` and `GET /health` returns `{"status": "ok"}`.
     - `POST /api/recommend` runs `check_input_guardrail` → `retrieve_titles` → `generate_recommendations` → `verify_output_guardrail` and returns structured JSON for cards or guardrail/no-match notices.
  3. Ensure zero user accounts, login screens, or watch-history persistence.
  4. Configure Render single-worker start command: `uvicorn src.app.server:app --host 0.0.0.0 --port $PORT`.
- **Exit Criteria:**
  - `GET /` serves `UI/index.html` with welcome message, 4 example prompts, search box, card layout, and exact TMDB/JustWatch footer.
  - `POST /api/recommend` returns grounded cards for valid queries, blocks piracy/injection/off-topic inputs, and returns relaxation suggestions on no-match queries.

---

## Phase 8: Testing

- **Goal:** Verify functional accuracy, guardrails, latency, and memory compliance across automated checks and a 20-question evaluation suite.
- **Tasks:**
  1. Write unit/integration tests covering:
     - Data cleaning rules (`Unknown` certificate fallback, `platform_group` normalization).
     - Retrieval filters (language, format, era/year, length, platform, free-to-watch, certificate, intensity, content to avoid, watching-with, `'more like <title>'`, and no-match relaxation).
     - Guardrails (out-of-dataset title refusal, piracy refusal, off-topic refusal, prompt-injection defense, no-spoilers check).
  2. Create and run the **20-question test suite** spanning real user vibes, multi-filter Indian language queries, edge cases, no-match queries, and adversarial prompts.
  3. Benchmark warm response latency (**< 5 seconds**) and peak process memory (**< 512 MB RAM**) locally under production-like startup conditions.
- **Exit Criteria:**
  - All **20 test questions pass** all functional, grounding, and guardrail checks.
  - Measured warm latency is **< 5 seconds** across test queries.
  - Peak server RAM remains safely below **512 MB**.

---

## Phase 9: Deploy on Render

- **Goal:** Publish Movie Buddy on a public Render free web service URL with `.env` secrets configured safely and verified live end-to-end.
- **Tasks:**
  1. Add deployment configuration (`render.yaml` or Render start command, e.g., `uvicorn ... --host 0.0.0.0 --port $PORT` with a single worker to keep RAM under 512 MB).
  2. Ensure the pre-built persistent ChromaDB directory (or build-step ingestion that cleans up intermediate memory) is available to the Render runtime without exceeding free-tier memory or build limits.
  3. Configure `GROQ_API_KEY` in Render dashboard environment variables (never in git).
  4. Deploy to Render free web service, warm the service, and run smoke tests (example prompts + adversarial guardrail check + latency check) against the live public URL.
- **Exit Criteria:**
  - Application is live and accessible on a public `*.onrender.com` URL.
  - Warm queries on the live Render deployment return grounded cards in **< 5 seconds** without out-of-memory errors (`512 MB` limit respected).
  - All Definition of Done criteria in [`docs/problemStatement.md`](./problemStatement.md) are satisfied: **20 test questions pass**, **live public Render link**, and **< 5s warm response time**.
