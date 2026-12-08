"""Phase 2 chunking module: 1 entity-level chunk per unique title."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_PROCESSED_DIR = Path("data/processed")
CLEANED_FILENAMES = ("titles_cleaned.jsonl", "titles_cleaned.json")
CHUNKS_FILENAME = "chunks.jsonl"
MAX_EMBED_CHARS = 1800
FREE_ACCESS_TYPES = {"free", "free with ads"}


def _clean_str(value: Any, default: str = "") -> str:
    """Return a stripped string or default when value is empty/missing."""
    if value is None:
        return default
    text = str(value).strip()
    if text.lower() in {"", "nan", "none", "null"}:
        return default
    return text


def _safe_int(value: Any, default: int = 0) -> int:
    """Convert value to int safely without raising on missing/blank values."""
    if value is None or isinstance(value, bool):
        return default
    try:
        text = str(value).strip()
        if not text or text.lower() in {"nan", "none", "null"}:
            return default
        return int(float(text))
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Convert value to float safely without raising on missing/blank values."""
    if value is None or isinstance(value, bool):
        return default
    try:
        text = str(value).strip()
        if not text or text.lower() in {"nan", "none", "null"}:
            return default
        return float(text)
    except (TypeError, ValueError):
        return default


def _to_list(value: Any) -> list[str]:
    """Normalize a list or comma/pipe-delimited string into unique non-empty strings."""
    if value is None:
        return []
    if isinstance(value, str):
        sep = "|" if "|" in value else ","
        items = [part.strip() for part in value.split(sep)]
    elif isinstance(value, (list, tuple, set)):
        items = [_clean_str(item) for item in value]
    else:
        items = [_clean_str(value)]

    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _pipe_encode(items: list[str]) -> str:
    """Encode a list as a delimiter-padded string for substring metadata filtering."""
    return f"|{'|'.join(items)}|" if items else ""


def _normalize_watch_entries(raw_entries: Any) -> list[dict[str, str]]:
    """Standardize India streaming entries using platform_group, access_type, checked_date."""
    if not isinstance(raw_entries, list):
        return []
    normalized: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for entry in raw_entries:
        if not isinstance(entry, dict):
            continue
        platform_group = _clean_str(entry.get("platform_group") or entry.get("platform"))
        access_type = _clean_str(entry.get("access_type")).lower()
        checked_date = _clean_str(
            entry.get("checked_date") or entry.get("as_of") or entry.get("date_checked")
        )
        if not platform_group:
            continue
        key = (platform_group, access_type, checked_date)
        if key not in seen:
            seen.add(key)
            normalized.append(
                {
                    "platform_group": platform_group,
                    "access_type": access_type,
                    "checked_date": checked_date,
                }
            )
    return normalized


def _extract_platforms(record: dict[str, Any], watch_entries: list[dict[str, str]]) -> list[str]:
    """Collect deduplicated clean platform names from watch entries or streaming_in."""
    platforms = _to_list([entry["platform_group"] for entry in watch_entries])
    if platforms:
        return platforms
    return _to_list(record.get("streaming_in"))


def build_semantic_document(record: dict[str, Any], max_chars: int = MAX_EMBED_CHARS) -> str:
    """Build spoiler-free semantic text for BAAI/bge-small-en-v1.5 embedding."""
    title = _clean_str(record.get("title"), "Untitled")
    year = _safe_int(record.get("release_year") or record.get("year"), 0)
    media_format = _clean_str(
        record.get("format") or record.get("type") or record.get("media_type"), "movie"
    ).lower()
    language = _clean_str(record.get("language"), "Unknown")
    genres = ", ".join(_to_list(record.get("genres")))
    mood = ", ".join(_to_list(record.get("mood")))
    themes = ", ".join(_to_list(record.get("themes")))
    keywords = ", ".join(_to_list(record.get("keywords"))[:10])
    cast = ", ".join(_to_list(record.get("top_cast") or record.get("cast")))
    director = _clean_str(record.get("director_or_creator"))
    rating = _safe_float(record.get("rating"), 0.0)
    watch_entries = _normalize_watch_entries(record.get("where_to_watch"))
    platforms = ", ".join(_extract_platforms(record, watch_entries))
    hook = _clean_str(record.get("one_line_hook") or record.get("hook"))
    overview = _clean_str(record.get("overview"))

    title_line = f"Title: {title} ({year})" if year > 0 else f"Title: {title}"
    header_parts = [title_line, f"Format: {media_format}", f"Language: {language}"]
    if genres:
        header_parts.append(f"Genres: {genres}")
    if mood:
        header_parts.append(f"Mood: {mood}")
    if themes:
        header_parts.append(f"Themes: {themes}")
    if keywords:
        header_parts.append(f"Keywords: {keywords}")
    if cast:
        header_parts.append(f"Cast: {cast}")
    if director:
        header_parts.append(f"Director/Creator: {director}")
    if rating > 0:
        header_parts.append(f"Rating: {rating:.1f}/10")
    if platforms:
        header_parts.append(f"Streaming: {platforms}")
    if hook:
        header_parts.append(f"Hook: {hook}")

    prefix = "\n".join(header_parts)
    if not overview:
        doc = prefix[:max_chars]
    else:
        remaining = max_chars - len(prefix) - len("\nOverview: ")
        if remaining <= 0:
            doc = prefix[:max_chars]
        else:
            if len(overview) > remaining:
                overview = overview[: max(0, remaining - 3)].rstrip() + "..."
            doc = f"{prefix}\nOverview: {overview}"

    if not doc.strip():
        raise ValueError("Generated chunk document is empty.")
    return doc


def build_chunk_metadata(record: dict[str, Any]) -> dict[str, str | int | float | bool]:
    """Build ChromaDB-safe scalar metadata combining filter fields and card display payload."""
    watch_entries = _normalize_watch_entries(record.get("where_to_watch"))
    platform_groups = _extract_platforms(record, watch_entries)
    is_free = (
        any(entry["access_type"] in FREE_ACCESS_TYPES for entry in watch_entries)
        or bool(record.get("free_to_watch", False))
        or bool(record.get("is_free", False))
    )
    content_tags = _to_list(
        record.get("content_notes") or record.get("content_tags") or record.get("content_warnings")
    )

    certificate = _clean_str(record.get("certification_in") or record.get("certificate"), "Unknown")
    media_format = _clean_str(
        record.get("format") or record.get("type") or record.get("media_type"), "movie"
    ).lower()
    title_id = _clean_str(record.get("title_id") or record.get("id") or record.get("tmdb_id"))
    title = _clean_str(record.get("title"), "Untitled")

    metadata: dict[str, str | int | float | bool] = {
        "title_id": title_id,
        "title": title,
        "original_title": _clean_str(record.get("original_title"), title),
        "format": media_format,
        "language": _clean_str(record.get("language"), "Unknown"),
        "industry": _clean_str(record.get("industry"), "Unknown"),
        "origin_country": _clean_str(record.get("origin_country"), "Unknown"),
        "year": _safe_int(record.get("release_year") or record.get("year"), 0),
        "era": _clean_str(record.get("era"), "Unknown"),
        "runtime_minutes": _safe_int(
            record.get("runtime_min") or record.get("runtime_minutes") or record.get("runtime"), 0
        ),
        "length_bucket": _clean_str(record.get("length_bucket")),
        "seasons": _safe_int(record.get("seasons"), 0),
        "episodes": _safe_int(record.get("episodes"), 0),
        "binge_hours": _safe_float(record.get("binge_hours"), 0.0),
        "status": _clean_str(record.get("status")),
        "certificate": certificate,
        "genres": _clean_str(record.get("genres")),
        "mood": _clean_str(record.get("mood")),
        "themes": _clean_str(record.get("themes")),
        "is_free": is_free,
        "intensity": _clean_str(record.get("intensity"), "Unknown"),
        "watch_with": _clean_str(record.get("watch_with")),
        "rating": _safe_float(record.get("rating"), 0.0),
        "vote_count": _safe_int(record.get("vote_count"), 0),
        "popularity": _safe_float(record.get("popularity"), 0.0),
        "platform_groups": _pipe_encode(platform_groups),
        "streaming_in": _clean_str(record.get("streaming_in")),
        "content_tags": _pipe_encode(content_tags),
        "director_or_creator": _clean_str(record.get("director_or_creator")),
        "top_cast": _clean_str(record.get("top_cast") or record.get("cast")),
        "one_line_hook": _clean_str(record.get("one_line_hook") or record.get("hook")),
        "overview": _clean_str(record.get("overview")),
        "poster_url": _clean_str(record.get("poster_url")),
        "watch_page_url": _clean_str(record.get("watch_page_url")),
        "tmdb_link": _clean_str(record.get("tmdb_url") or record.get("tmdb_link")),
        "imdb_url": _clean_str(record.get("imdb_url")),
        "data_as_of": _clean_str(record.get("data_as_of")),
        "where_to_watch_json": json.dumps(watch_entries, ensure_ascii=False),
    }
    return metadata


def chunk_title_record(record: dict[str, Any]) -> dict[str, Any]:
    """Convert one cleaned title record into a ChromaDB chunk dict."""
    raw_id = record.get("title_id") or record.get("id") or record.get("tmdb_id") or record.get("title")
    title_id = _clean_str(raw_id)
    if not title_id:
        raise ValueError("Title record must contain a non-empty 'title_id', 'id', 'tmdb_id', or 'title'.")
    return {
        "id": title_id,
        "document": build_semantic_document(record),
        "metadata": build_chunk_metadata(record),
    }


def chunk_dataset(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build 1 deduplicated non-empty chunk per unique title from cleaned Phase 1 records."""
    chunks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for record in records:
        chunk = chunk_title_record(record)
        if not chunk["document"].strip():
            continue
        if chunk["id"] in seen_ids:
            continue
        seen_ids.add(chunk["id"])
        chunks.append(chunk)
    return chunks


def _load_cleaned_records(processed_dir: Path) -> list[dict[str, Any]]:
    """Load Phase 1 cleaned records from data/processed or raise a clear error."""
    for filename in CLEANED_FILENAMES:
        path = processed_dir / filename
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".jsonl":
            return [json.loads(line) for line in text.splitlines() if line.strip()]
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError(f"Expected a JSON list in {path}")
        return data
    raise FileNotFoundError(
        f"Phase 1 cleaned data not found in '{processed_dir}'. "
        "Run Phase 1 ingestion first to generate titles_cleaned.jsonl or titles_cleaned.json."
    )


def run_phase2_chunking(processed_dir: Path = DEFAULT_PROCESSED_DIR) -> list[dict[str, Any]]:
    """Read Phase 1 cleaned data, generate 1 chunk per title, and save chunks.jsonl."""
    records = _load_cleaned_records(processed_dir)
    chunks = chunk_dataset(records)
    processed_dir.mkdir(parents=True, exist_ok=True)
    out_path = processed_dir / CHUNKS_FILENAME
    with out_path.open("w", encoding="utf-8") as fh:
        for chunk in chunks:
            fh.write(json.dumps(chunk, ensure_ascii=False) + "\n")
    return chunks


if __name__ == "__main__":
    generated = run_phase2_chunking()
    print(f"Saved {len(generated)} chunks to {DEFAULT_PROCESSED_DIR / CHUNKS_FILENAME}")
