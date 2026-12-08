# Movie Buddy — System Architecture

> **Source Reference:** Derived from [`docs/problemStatement.md`](./problemStatement.md).
> **Schema Note:** Exact column names from `data/movie_buddy_starter_3000.xlsx` (`Data dictionary` and `Sources and credits` sheets) remain pending restoration of an uncorrupted `.xlsx` file. Pipeline stages below parameterize column mappings against the known dataset rules (`platform_group` for platforms, empty certificate mapped to `Unknown`, and TMDB + JustWatch metadata).

---

## 1. Architectural Overview

Movie Buddy is a **stateless, dataset-grounded RAG chatbot** designed to run within a **512 MB RAM** free-tier Render web service using **Python 3.11** and **free tools only**.

To satisfy the **under-5-second warm response target** and strict memory ceiling, the system is split into two independent stages:

1. **Offline Ingestion Pipeline (Phases 1–3):** Runs locally/at build time to clean the 3,000-title Excel workbook, construct title documents and filterable metadata, compute embeddings with **FastEmbed (`BAAI/bge-small-en-v1.5` ONNX)**, and persist the vector index in **local ChromaDB**.
2. **Online Retrieval & Generation Pipeline (Phases 4–7):** Runs inside the live web service to enforce guardrails, extract structured filters and vibe semantics, query pre-indexed ChromaDB, generate grounded recommendations via the **Groq free tier**, and render results as UI cards.

```mermaid
flowchart LR
    subgraph OFFLINE["Offline Ingestion"]
        XLSX["data/movie_buddy_starter_3000.xlsx<br/>3,000 Titles and Where to Watch"]
        ING["Clean, Join, and Chunk<br/>Metadata and Vibe Text"]
        EMB_OFF["FastEmbed ONNX<br/>BAAI/bge-small-en-v1.5"]
        XLSX --> ING --> EMB_OFF
    end

    CHROMA[("Local Persistent ChromaDB<br/>Vectors and Filterable Metadata")]
    EMB_OFF --> CHROMA

    subgraph ONLINE["Online Retrieval and Generation"]
        UI["Chat UI<br/>Welcome, 4 Prompts, Cards, Footer"]
        GUARD_IN["Input Guardrails<br/>Topic, Anti-Piracy, Prompt Injection"]
        RET["Filter Extraction and<br/>ChromaDB Hybrid Search"]
        GROQ["Groq Free Tier LLM<br/>Grounded Picks and Why It Matches"]
        GUARD_OUT["Output Guardrails<br/>Dataset Verification and No Spoilers"]
        UI --> GUARD_IN --> RET --> GROQ --> GUARD_OUT --> UI
    end

    CHROMA -.->|"Read-only queries"| RET
```

### Key Design Decisions

| Constraint | Architectural Choice | Rationale |
|---|---|---|
| **512 MB RAM on Render Free Tier** | FastEmbed (`BAAI/bge-small-en-v1.5`, ONNX) instead of PyTorch / `sentence-transformers` | Eliminates multi-hundred-MB PyTorch runtime overhead so embedding inference fits in 512 MB alongside the web server and ChromaDB. |
| **< 5s Warm Response Latency** | Pre-built persistent ChromaDB + Groq free-tier inference | Avoids runtime Excel parsing or re-embedding 3,000 titles; online requests embed only the user query and run fast vector + metadata lookup. |
| **Zero Hallucination / Strict Grounding** | Closed-world retrieval from ChromaDB + post-generation verification | LLM receives only retrieved records from the 3,000-title dataset; outputs are checked against retrieved metadata before rendering. |
| **No Accounts / No Paid APIs** | Stateless request handling; `.env` holds Groq API key only | Zero database/auth overhead for user state and zero external scraping or paid API calls. |

---

## 2. Offline Ingestion Architecture (Phases 1–3)

The offline pipeline converts the static Excel workbook into a pre-indexed, query-ready local ChromaDB store. It executes outside the hot request path (during setup or CI/build packaging).

```mermaid
flowchart TD
    SRC["Source Workbook<br/>data/movie_buddy_starter_3000.xlsx"]
    S1["Read Sheets<br/>Titles, Where to watch,<br/>Data dictionary, Sources and credits"]
    S2["Clean and Normalize<br/>Empty certificate to Unknown<br/>Use platform_group for platform names"]
    S3["Join Availability<br/>Aggregate India platforms, access type<br/>subscription, free, rent, buy,<br/>and checked date per title"]
    S4["Build Chunks<br/>One semantic document per title<br/>Title, format, hook, overview, vibe/themes"]
    S5["Attach Metadata Schema<br/>language, format, year, runtime/seasons,<br/>certificate, platform_group, free flag,<br/>rating, tmdb_link, checked_date"]
    S6["Compute Embeddings<br/>FastEmbed ONNX<br/>BAAI/bge-small-en-v1.5"]
    S7[("Persist to ChromaDB<br/>Local directory committed or<br/>packaged for Render deploy")]

    SRC --> S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7
```

### Offline Stage Responsibilities

1. **Load & Clean (`Phase 1`):**
   - Load `Titles` and `Where to watch` from `data/movie_buddy_starter_3000.xlsx` (validated against `Data dictionary` once available).
   - Normalize missing or empty certificates to `Unknown`.
   - Standardize platform identifiers strictly using `platform_group`.
   - Join India streaming availability rows (`platform_group`, access type in `{subscription, free, rent, buy}`, and availability-checked date) onto each title record.
2. **Chunking Strategy (`Phase 2`):**
   - **Title-level granularity:** Create one self-contained semantic document per title (3,000 chunks total) rather than splitting plots across arbitrary token windows. This preserves complete mood, theme, hook, and overview context for every candidate and prevents partial-title mismatches.
   - **Dual representation:**
     - *Embedded text:* Title, format (movie/series), language, genres/themes/mood cues, one-line hook, and overview (used for vibe and `'more like <title>'` semantic matching).
     - *Structured metadata:* Exact filterable attributes (language, movie vs. series, release year/era, runtime or season count, certificate, `platform_group` list, free-to-watch indicator, intensity/content-warning tags, rating, checked date, and TMDB URL).
3. **Embedding & Persistence (`Phase 3`):**
   - Generate dense vectors with `FastEmbed` using `BAAI/bge-small-en-v1.5` (ONNX).
   - Write documents, embeddings, and metadata into a persistent local `ChromaDB` collection so the online service only performs read queries.

---

## 3. Online Retrieval & Generation Architecture (Phases 4–7)

The online service handles stateless user messages, enforces all safety and scope guardrails, runs hybrid semantic + metadata retrieval against local ChromaDB, and formats up to 5 verified picks via Groq.

```mermaid
flowchart TD
    IN["User Message from Chat UI<br/>Natural language vibe and filters"]
    G_IN{"Input Guardrails<br/>Valid movie or series query<br/>and no piracy or injection?"}
    DECLINE["Safe Refusal Response<br/>Decline off-topic or piracy request<br/>Suggest legal platforms if relevant"]

    PARSE["Query Analyzer<br/>Extract filters: language, format, era/year,<br/>length, platform, free, certificate,<br/>intensity, avoid, watching with<br/>and vibe or 'more like title'"]

    ANCHOR{"Similarity Query<br/>'more like title'?"}
    LOOKUP["Dataset Title Lookup<br/>Find anchor title in ChromaDB<br/>Use anchor vibe/overview as query"]
    QEMB["Embed Query or Vibe<br/>FastEmbed ONNX<br/>BAAI/bge-small-en-v1.5"]

    SEARCH["ChromaDB Query<br/>Metadata where-filters plus<br/>cosine similarity top-K"]
    FOUND{"Matching titles<br/>found?"}
    NOMATCH["No-Match Fallback<br/>State no titles match and<br/>suggest which filter to relax"]

    LLM["Groq Free Tier LLM<br/>Generate up to 5 picks from<br/>retrieved records only<br/>Hook and why it matches"]
    G_OUT{"Output Guardrails<br/>All titles, platforms, years,<br/>ratings in retrieved set?<br/>No spoilers?"}
    RETRY["Filter or Re-prompt<br/>Strip unverified claims"]
    CARDS["Render Result Cards in UI<br/>Title, format, year, language, runtime/seasons,<br/>rating, hook, why it matches,<br/>India watch info, TMDB link, footer"]

    IN --> G_IN
    G_IN -->|"Blocked"| DECLINE
    G_IN -->|"Allowed"| PARSE
    PARSE --> ANCHOR
    ANCHOR -->|"Yes"| LOOKUP --> QEMB
    ANCHOR -->|"No"| QEMB
    QEMB --> SEARCH --> FOUND
    FOUND -->|"0 results"| NOMATCH
    FOUND -->|"1 to K results"| LLM
    LLM --> G_OUT
    G_OUT -->|"Violation"| RETRY --> CARDS
    G_OUT -->|"Verified"| CARDS
```

### Online Component Breakdown

1. **UI Layer (`Phase 7`):**
   - Renders welcome message, **4 clickable example prompts**, chat input box, and recommendation **cards** (up to 5 picks per response).
   - Displays the mandatory static footer:
     `This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch.`
   - Maintains no user accounts, login state, or persistent watch history.

2. **Input Guardrails (`Phase 6`):**
   - **Prompt-injection defense:** System instructions remain isolated from user text; directives inside user messages attempting to override rules are ignored.
   - **Topic boundary:** Non-movie/series requests are politely declined.
   - **Anti-piracy enforcement:** Requests for downloads, torrents, or free links to paid titles are refused, redirecting users to legal Indian streaming options in the dataset.

3. **Query Understanding & Hybrid Retrieval (`Phase 4`):**
   - **Filter Extraction:** Extracts structured constraints (language, movie/series, era/year, runtime/seasons limit, `platform_group`, free-to-watch, certificate, intensity, content to avoid, watching-with context).
   - **Vibe & Similarity Routing:**
     - Standard vibe requests embed the mood, themes, and plot description with `BAAI/bge-small-en-v1.5`.
     - `'more like <title>'` queries first look up the anchor title inside the 3,000-title dataset (falling back cleanly if the anchor title is absent or matches no filtered peers) and search by its semantic profile.
   - **ChromaDB Execution & Fallback:** Applies deterministic metadata filtering alongside vector similarity search. If zero candidates remain, the **No-Match Fallback** informs the user and identifies the tightest filter(s) to relax (e.g., relaxing runtime, platform, or free-only constraint).

4. **Grounded Generation & Output Verification (`Phases 5–6`):**
   - **Groq Free Tier Generation:** Receives *only* the retrieved ChromaDB title records (capped to top candidates for up to 5 final picks) and synthesizes the `one-line hook` and `why it matches` explanation without adding spoilers.
   - **Output Verification:** Validates that every returned title, format, release year, rating, `platform_group`, access type (`subscription`, `free`, `rent`, `buy`), checked date, and TMDB link matches the retrieved dataset records verbatim.

---

## 4. Deployment & Runtime Topology (Phase 9)

```mermaid
flowchart LR
    USER["User Browser<br/>India"] -->|"HTTPS"| RENDER["Render Free Web Service<br/>512 MB RAM, Python 3.11"]

    subgraph CONTAINER["Single Web Process"]
        APP["Web App and Chat UI"]
        FE["FastEmbed ONNX<br/>Query Embedding"]
        CDB[("Persistent ChromaDB<br/>3,000 Indexed Titles")]
        APP --> FE
        APP --> CDB
    end

    RENDER --> APP
    APP -->|"HTTPS with GROQ_API_KEY from .env"| GROQ_API["Groq Free Tier API"]
```

- **Secrets Management:** `GROQ_API_KEY` is loaded from `.env` locally or Render environment variables in production and is never committed to version control.
- **Cold-Start & Warm Latency:** Pre-loading the ChromaDB collection and `BAAI/bge-small-en-v1.5` ONNX session at server startup avoids per-request initialization overhead, keeping warm responses under the **5-second** SLA.
- **No External Data Leakage:** No live TMDB, JustWatch, or web-scraping calls occur at runtime; all title facts and availability snapshots originate exclusively from `data/movie_buddy_starter_3000.xlsx`.
