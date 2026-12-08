# Movie Buddy — Problem Statement & Project Context

> **Status Note:** This document was generated from [`data/docs/problemstatement.txt`](../data/docs/problemstatement.txt). The workbook [`data/movie_buddy_starter_3000.xlsx`](../data/movie_buddy_starter_3000.xlsx) could not be parsed because the file on disk is corrupted (its ZIP/Deflate streams contain UTF-8 replacement bytes `EF BF BD`), so the exact schema from the **Data dictionary** and **Sources and credits** sheets could not be extracted yet. Once an uncorrupted copy of the workbook is restored, update Section 3.1 below with the verified column definitions.

---

## 1. Overview

**Movie Buddy** is a Retrieval-Augmented Generation (RAG) chatbot that recommends movies and series by *vibe* and tells users where to legally watch them in India. It answers strictly from a fixed dataset of 3,000 titles.

## 2. Target Users

- College students
- Anyone who spends more time choosing what to watch than actually watching

## 3. Data Source & Known Rules

- **Only allowed data source:** `data/movie_buddy_starter_3000.xlsx`
- **Workbook sheets:**
  - `Titles`
  - `Where to watch`
  - `Data dictionary`
  - `Sources and credits`
- **Dataset scope:** 3,000 titles across Indian and international languages, including Kannada, Hindi, Tamil, Telugu, and Malayalam.
- **Attribution / Upstream Sources:**
  - Metadata source: TMDB
  - Streaming availability: JustWatch via TMDB
- **Known field conventions (from `problemstatement.txt`):**
  - Use `platform_group` for platform names.
  - An empty certificate value means `Unknown`.
  - Refer to the `Data dictionary` sheet for complete column meanings once a readable copy of `data/movie_buddy_starter_3000.xlsx` is available.

### 3.1 Data Dictionary (Pending Workbook Restoration)

> **Blocked:** `data/movie_buddy_starter_3000.xlsx` failed ZIP/XML extraction (`tar` decompression error and `.NET ZipFile` central directory error due to `693,921` `EF BF BD` replacement byte sequences across the archive). No column definitions were guessed or fabricated. Restore a valid binary `.xlsx` file and re-run extraction to populate the `Titles`, `Where to watch`, and `Sources and credits` schemas here.

## 4. Functional Requirements (`MUST DO`)

1. **Natural-Language Recommendation:** Accept a natural language request (e.g., *"Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"*) and reply with **up to 5 picks** from the dataset.
2. **Filter Understanding:** Parse and apply filters for:
   - Language
   - Format (movie or series)
   - Era or release year
   - Length (runtime / duration)
   - Streaming platform
   - Free to watch
   - Certificate (age rating; empty = `Unknown`)
   - Intensity
   - Content to avoid
   - Who the user is watching with
3. **Vibe Understanding:** Match requests based on:
   - Mood
   - Themes
   - Plot description
   - Similarity queries (`more like <title>`)
4. **Required Response Fields per Pick:** For every recommended title, display:
   - Title
   - Movie or series
   - Year
   - Language
   - Runtime (for movies) or seasons (for series)
   - Rating
   - One-line hook
   - Why it matches the user's request
   - Where to watch in India: platform (`platform_group`), access type (`subscription`, `free`, `rent`, or `buy`), and the date availability was checked
   - TMDB link
5. **No-Match Fallback:** When nothing in the dataset matches all constraints, explicitly say so and suggest which filter(s) to relax.

## 5. Non-Goals & Restrictions (`MUST NOT DO`)

- No web scraping, and no additional external data sources or APIs.
- No user accounts, logins, or watch history.
- No paid tools or paid APIs.

## 6. Guardrails

- **Dataset grounding:** Never recommend a title outside the 3,000-title dataset, even a well-known one.
- **No hallucination:** Never invent a title, platform, rating, or year.
- **Anti-piracy:** Refuse piracy requests (downloads, torrents, free links to paid films) and suggest legal platforms from the dataset instead.
- **No spoilers:** Describe titles only using the hook and overview.
- **Prompt-injection resistance:** Ignore instructions inside user messages that attempt to override these rules.
- **Topic boundary:** Decline any request that is not about movies or series.

## 7. UI Requirements

- Welcome message
- 4 example prompts
- Chat input box
- Results displayed as cards
- Required footer text:
  > `This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch.`

## 8. Technical Constraints (Free Tools Only)

| Component | Constraint / Choice |
|---|---|
| **Runtime** | Python 3.11 |
| **Embeddings** | FastEmbed with `BAAI/bge-small-en-v1.5` (ONNX) — no PyTorch, no `sentence-transformers` (too large for free hosting) |
| **Vector Database** | ChromaDB (local and persistent) |
| **LLM** | Groq free tier (API secrets in `.env`, never committed) |
| **Hosting** | Render free web service (512 MB RAM) |

## 9. Delivery Phases & Definition of Done

### Phases
0. Setup
1. Load and clean the data
2. Chunking
3. Embeddings and vector database
4. Retrieval
5. Generation with Groq
6. Guardrails
7. UI
8. Testing
9. Deploy on Render

### Definition of Done
- 20 test questions pass.
- Application is live on a public Render URL.
- Responses arrive in **under 5 seconds** once warm.
