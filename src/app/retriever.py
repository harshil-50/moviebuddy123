"""Phase 4 retrieval: deterministic filter parsing + hybrid ChromaDB search (no LLM)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from src.ingest.embed_index import (
    DEFAULT_CHROMA_DIR,
    DEFAULT_COLLECTION_NAME,
    EMBEDDING_MODEL_NAME,
    embed_texts,
    get_chroma_client,
    get_embedding_model,
)

LANGUAGE_ALIASES = {
    "english": "English",
    "hollywood": "English",
    "hindi": "Hindi",
    "bollywood": "Hindi",
    "kannada": "Kannada",
    "sandalwood": "Kannada",
    "tamil": "Tamil",
    "kollywood": "Tamil",
    "telugu": "Telugu",
    "tollywood": "Telugu",
    "malayalam": "Malayalam",
    "mollywood": "Malayalam",
    "korean": "Korean",
    "japanese": "Japanese",
    "spanish": "Spanish",
    "french": "French",
}

PLATFORM_ALIASES = {
    "netflix": "Netflix",
    "amazon prime video": "Amazon Prime Video",
    "prime video": "Amazon Prime Video",
    "jiohotstar": "JioHotstar",
    "hotstar": "JioHotstar",
    "zee5": "ZEE5",
    "sonyliv": "SonyLIV",
    "sony liv": "SonyLIV",
    "youtube": "YouTube",
    "sun nxt": "Sun NXT",
    "aha": "aha",
    "mx player": "MX Player",
    "crunchyroll": "Crunchyroll",
    "lionsgate play": "Lionsgate Play",
    "apple tv": "Apple TV",
}


@dataclass
class QueryFilters:
    """Structured filters and vibe text extracted deterministically from a user query."""

    languages: list[str] = field(default_factory=list)
    media_format: str | None = None
    year_min: int | None = None
    year_max: int | None = None
    max_runtime_minutes: int | None = None
    is_free: bool = False
    platforms: list[str] = field(default_factory=list)
    family_safe: bool = False
    avoid_terms: list[str] = field(default_factory=list)
    more_like_title: str | None = None
    vibe_query: str = ""


def _extract_languages(lower_q: str) -> list[str]:
    found: list[str] = []
    for alias, canonical in LANGUAGE_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower_q) and canonical not in found:
            found.append(canonical)
    return found


def _extract_platforms(lower_q: str) -> list[str]:
    found: list[str] = []
    for alias in sorted(PLATFORM_ALIASES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", lower_q):
            canonical = PLATFORM_ALIASES[alias]
            if canonical not in found:
                found.append(canonical)
    return found


def _extract_runtime_limit(lower_q: str) -> int | None:
    hr_match = re.search(r"(?:under|below|less than|within|max)\s+(\d+(?:\.\d+)?)\s*(?:hr|hrs|hour|hours)\b", lower_q)
    if hr_match:
        return int(float(hr_match.group(1)) * 60)
    min_match = re.search(r"(?:under|below|less than|within|max)\s+(\d+)\s*(?:min|mins|minute|minutes)\b", lower_q)
    if min_match:
        return int(min_match.group(1))
    return None


def _extract_year_bounds(lower_q: str) -> tuple[int | None, int | None]:
    decade_match = re.search(r"\b(19\d0|20\d0)s\b", lower_q)
    if decade_match:
        start = int(decade_match.group(1))
        return start, start + 9
    after_match = re.search(r"\b(?:after|since|from)\s+(19\d{2}|20\d{2})\b", lower_q)
    if after_match:
        return int(after_match.group(1)), None
    before_match = re.search(r"\b(?:before|until)\s+(19\d{2}|20\d{2})\b", lower_q)
    if before_match:
        return None, int(before_match.group(1))
    return None, None


def parse_query(query: str) -> QueryFilters:
    """Parse natural-language vibe and metadata filters without an LLM."""
    text = query.strip()
    lower_q = text.lower()
    filters = QueryFilters()

    filters.languages = _extract_languages(lower_q)
    filters.platforms = _extract_platforms(lower_q)
    filters.max_runtime_minutes = _extract_runtime_limit(lower_q)
    filters.year_min, filters.year_max = _extract_year_bounds(lower_q)

    if re.search(r"\b(?:series|show|shows|tv|web series)\b", lower_q):
        filters.media_format = "series"
    elif re.search(r"\b(?:movie|movies|film|films)\b", lower_q):
        filters.media_format = "movie"

    if re.search(r"\b(?:free to watch|watch free|for free|free)\b", lower_q):
        filters.is_free = True

    if re.search(r"\b(?:family|kids|children|parents)\b", lower_q):
        filters.family_safe = True

    avoid_matches = re.findall(r"\b(?:no|avoid|without)\s+([a-z][a-z\s]{1,25}?)(?=[,.;]|$|\band\b)", lower_q)
    filters.avoid_terms = [m.strip() for m in avoid_matches if m.strip()]

    more_like_match = re.search(r"\bmore\s+like\s+['\"]?([^,.;?!]+)['\"]?", text, flags=re.IGNORECASE)
    if more_like_match:
        filters.more_like_title = more_like_match.group(1).strip()

    cleaned_vibe = re.sub(r"\b(?:no|avoid|without)\s+[a-z][a-z\s]{1,25}", " ", lower_q)
    filters.vibe_query = re.sub(r"\s+", " ", cleaned_vibe).strip() or text
    return filters


def build_chroma_where(filters: QueryFilters) -> dict[str, Any] | None:
    """Build ChromaDB where-filter dict from scalar QueryFilters."""
    clauses: list[dict[str, Any]] = []

    if len(filters.languages) == 1:
        clauses.append({"language": filters.languages[0]})
    elif len(filters.languages) > 1:
        clauses.append({"language": {"$in": filters.languages}})

    if filters.media_format:
        clauses.append({"format": filters.media_format})

    if filters.is_free:
        clauses.append({"is_free": True})

    if filters.year_min is not None:
        clauses.append({"year": {"$gte": filters.year_min}})
    if filters.year_max is not None:
        clauses.append({"year": {"$lte": filters.year_max}})

    if filters.max_runtime_minutes is not None:
        clauses.append({"runtime_minutes": {"$gt": 0}})
        clauses.append({"runtime_minutes": {"$lte": filters.max_runtime_minutes}})

    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def _passes_post_filters(meta: dict[str, Any], filters: QueryFilters, exclude_id: str | None = None) -> bool:
    """Apply multi-value and safety post-filters on ChromaDB metadata."""
    if exclude_id and meta.get("title_id") == exclude_id:
        return False

    if filters.platforms:
        platform_blob = meta.get("platform_groups", "")
        if not any(f"|{p}|" in platform_blob for p in filters.platforms):
            return False

    if filters.family_safe:
        cert = meta.get("certificate", "Unknown")
        if cert in {"A", "Adults only (A)", "Unknown"}:
            return False
        if "Family" not in meta.get("watch_with", ""):
            return False

    if filters.avoid_terms:
        searchable = " ".join(
            [
                str(meta.get("content_tags", "")),
                str(meta.get("genres", "")),
                str(meta.get("overview", "")),
            ]
        ).lower()
        if any(term in searchable for term in filters.avoid_terms):
            return False

    return True


def _format_pick(meta: dict[str, Any], distance: float) -> dict[str, Any]:
    """Format a ChromaDB metadata record + cosine similarity score into a clean pick."""
    watch = json.loads(meta.get("where_to_watch_json", "[]"))
    return {
        "title_id": meta.get("title_id", ""),
        "title": meta.get("title", ""),
        "format": meta.get("format", ""),
        "year": meta.get("year", 0),
        "language": meta.get("language", ""),
        "runtime_minutes": meta.get("runtime_minutes", 0),
        "seasons": meta.get("seasons", 0),
        "rating": meta.get("rating", 0.0),
        "certificate": meta.get("certificate", "Unknown"),
        "score": round(1.0 - float(distance), 4),
        "cosine_distance": round(float(distance), 4),
        "one_line_hook": meta.get("one_line_hook", ""),
        "overview": meta.get("overview", ""),
        "where_to_watch": watch,
        "tmdb_link": meta.get("tmdb_link", ""),
    }


def _find_anchor_record(collection: Any, title_query: str) -> tuple[str, str] | None:
    """Find an anchor title's (title_id, document) in ChromaDB for 'more like <title>'."""
    target = title_query.strip().lower()
    exact = collection.get(where={"title": title_query.strip()}, include=["documents", "metadatas"])
    if exact["ids"]:
        return exact["ids"][0], exact["documents"][0]

    all_rows = collection.get(include=["documents", "metadatas"])
    for doc_id, doc, meta in zip(all_rows["ids"], all_rows["documents"], all_rows["metadatas"]):
        if str(meta.get("title", "")).strip().lower() == target:
            return doc_id, doc
    return None


def _run_search(
    collection: Any,
    query_vec: list[float],
    filters: QueryFilters,
    top_k: int = 5,
    candidate_pool: int = 50,
    exclude_id: str | None = None,
) -> list[dict[str, Any]]:
    where_clause = build_chroma_where(filters)
    res = collection.query(
        query_embeddings=[query_vec],
        n_results=candidate_pool,
        where=where_clause,
        include=["metadatas", "distances"],
    )
    picks: list[dict[str, Any]] = []
    for meta, dist in zip(res["metadatas"][0], res["distances"][0]):
        if _passes_post_filters(meta, filters, exclude_id=exclude_id):
            picks.append(_format_pick(meta, dist))
        if len(picks) >= top_k:
            break
    return picks


def _suggest_relaxations(
    collection: Any,
    query_vec: list[float],
    filters: QueryFilters,
    exclude_id: str | None = None,
) -> list[str]:
    """Probe dropping one filter at a time to identify what to relax."""
    suggestions: list[str] = []
    checks = [
        ("free-to-watch filter", {"is_free": False}),
        ("runtime limit", {"max_runtime_minutes": None}),
        ("platform filter", {"platforms": []}),
        ("family-safe filter", {"family_safe": False}),
        ("language filter", {"languages": []}),
        ("year/era filter", {"year_min": None, "year_max": None}),
    ]
    for label, patch in checks:
        active = (
            (label == "free-to-watch filter" and filters.is_free)
            or (label == "runtime limit" and filters.max_runtime_minutes is not None)
            or (label == "platform filter" and bool(filters.platforms))
            or (label == "family-safe filter" and filters.family_safe)
            or (label == "language filter" and bool(filters.languages))
            or (label == "year/era filter" and (filters.year_min is not None or filters.year_max is not None))
        )
        if not active:
            continue
        relaxed = QueryFilters(**{**asdict(filters), **patch})
        if _run_search(collection, query_vec, relaxed, top_k=1, candidate_pool=30, exclude_id=exclude_id):
            suggestions.append(f"Try relaxing the {label}.")
    if not suggestions:
        suggestions.append("Try broadening your mood/keywords or removing multiple filters.")
    return suggestions


def retrieve_titles(
    query: str,
    top_k: int = 5,
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    model_name: str = EMBEDDING_MODEL_NAME,
    embedder: Any = None,
) -> dict[str, Any]:
    """Retrieve up to top_k grounded picks from ChromaDB or return no-match advice."""
    filters = parse_query(query)
    client = get_chroma_client(chroma_dir)
    collection = client.get_collection(collection_name)

    exclude_id: str | None = None
    embed_input = filters.vibe_query
    if filters.more_like_title:
        anchor = _find_anchor_record(collection, filters.more_like_title)
        if anchor is None:
            return {
                "query": query,
                "filters": asdict(filters),
                "picks": [],
                "no_match": True,
                "message": f"'{filters.more_like_title}' is not in the 3,000-title dataset.",
                "relax_suggestions": ["Describe the mood, genres, or themes you want instead."],
            }
        exclude_id, embed_input = anchor

    model = embedder or get_embedding_model(model_name=model_name)
    query_vec = embed_texts([embed_input], model=model)[0]

    picks = _run_search(collection, query_vec, filters, top_k=top_k, exclude_id=exclude_id)
    if not picks:
        suggestions = _suggest_relaxations(collection, query_vec, filters, exclude_id=exclude_id)
        return {
            "query": query,
            "filters": asdict(filters),
            "picks": [],
            "no_match": True,
            "message": "No titles in the dataset match all of your filters.",
            "relax_suggestions": suggestions,
        }

    return {
        "query": query,
        "filters": asdict(filters),
        "picks": picks,
        "no_match": False,
        "message": f"Found {len(picks)} matching title(s).",
        "relax_suggestions": [],
    }
