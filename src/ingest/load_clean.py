"""Phase 1 ingestion: load and clean all sheets from movie_buddy_starter_3000.xlsx using openpyxl."""

from __future__ import annotations

import json
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

DEFAULT_XLSX_PATH = Path("data/movie_buddy_starter_3000.xlsx")
DEFAULT_PROCESSED_DIR = Path("data/processed")

REQUIRED_SHEETS = ("Titles", "Where to watch", "Data dictionary", "Sources and credits")

EXPECTED_TITLES_COLUMNS = (
    "title_id",
    "type",
    "title",
    "original_title",
    "language",
    "industry",
    "origin_country",
    "release_year",
    "era",
    "runtime_min",
    "length_bucket",
    "seasons",
    "episodes",
    "binge_hours",
    "status",
    "certification_in",
    "genres",
    "keywords",
    "mood",
    "themes",
    "intensity",
    "watch_with",
    "content_notes",
    "hook",
    "overview",
    "director_or_creator",
    "top_cast",
    "rating",
    "vote_count",
    "popularity",
    "streaming_in",
    "free_to_watch",
    "watch_page_url",
    "poster_url",
    "tmdb_url",
    "imdb_url",
    "has_plot",
    "search_text",
    "data_as_of",
)

EXPECTED_WATCH_COLUMNS = (
    "title_id",
    "title",
    "platform",
    "platform_group",
    "access_type",
    "region",
    "as_of",
)

FREE_ACCESS_TYPES = {"free", "free with ads"}


def _clean_str(value: Any, default: str = "") -> str:
    """Normalize text values safely, turning None/NaN markers into default."""
    if value is None:
        return default
    text = str(value).strip()
    if text.lower() in {"", "nan", "none", "null"}:
        return default
    return text


def _clean_int(value: Any) -> int | None:
    """Parse an integer safely or return None when missing."""
    if value is None or isinstance(value, bool):
        return None
    text = _clean_str(value)
    if not text:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def _clean_float(value: Any) -> float | None:
    """Parse a float safely or return None when missing."""
    if value is None or isinstance(value, bool):
        return None
    text = _clean_str(value)
    if not text:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _clean_bool(value: Any, default: bool = False) -> bool:
    """Parse booleans safely across Excel bools and text representations."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = _clean_str(value).lower()
    if text in {"true", "1", "yes"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    return default


def _read_sheet_rows(wb: openpyxl.Workbook, sheet_name: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Read header and non-empty data rows from an openpyxl worksheet."""
    ws = wb[sheet_name]
    rows_iter = ws.iter_rows(values_only=True)
    try:
        raw_header = next(rows_iter)
    except StopIteration as exc:
        raise ValueError(f"Sheet '{sheet_name}' is empty (missing header row).") from exc

    headers = [_clean_str(col) for col in raw_header]
    while headers and headers[-1] == "":
        headers.pop()

    data_rows: list[tuple[Any, ...]] = []
    for row in rows_iter:
        if any(cell is not None and _clean_str(cell) != "" for cell in row):
            data_rows.append(row[: len(headers)])
    return headers, data_rows


def _validate_columns(sheet_name: str, actual: list[str], expected: tuple[str, ...]) -> None:
    """Ensure all expected columns exist in the sheet header."""
    missing = [col for col in expected if col not in actual]
    if missing:
        raise ValueError(f"Sheet '{sheet_name}' is missing required columns: {missing}")


def _clean_watch_rows(headers: list[str], rows: list[tuple[Any, ...]]) -> list[dict[str, str]]:
    """Clean 'Where to watch' rows using platform_group for platform names."""
    cleaned: list[dict[str, str]] = []
    for idx, row in enumerate(rows, start=2):
        raw = dict(zip(headers, row))
        title_id = _clean_str(raw.get("title_id"))
        if not title_id:
            raise ValueError(f"'Where to watch' row {idx} is missing title_id.")
        platform_group = _clean_str(raw.get("platform_group")) or _clean_str(raw.get("platform"))
        if not platform_group:
            raise ValueError(f"'Where to watch' row {idx} ({title_id}) is missing platform_group.")
        cleaned.append(
            {
                "title_id": title_id,
                "title": _clean_str(raw.get("title")),
                "platform": _clean_str(raw.get("platform")),
                "platform_group": platform_group,
                "access_type": _clean_str(raw.get("access_type")),
                "region": _clean_str(raw.get("region"), "IN"),
                "as_of": _clean_str(raw.get("as_of")),
            }
        )
    return cleaned


def _clean_title_rows(
    headers: list[str],
    rows: list[tuple[Any, ...]],
    watch_by_title: dict[str, list[dict[str, str]]],
) -> list[dict[str, Any]]:
    """Clean and validate all rows from the Titles sheet."""
    cleaned: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, row in enumerate(rows, start=2):
        raw = dict(zip(headers, row))
        title_id = _clean_str(raw.get("title_id"))
        title = _clean_str(raw.get("title"))
        if not title_id:
            raise ValueError(f"'Titles' row {idx} is missing title_id.")
        if title_id in seen_ids:
            raise ValueError(f"Duplicate title_id '{title_id}' found at 'Titles' row {idx}.")
        if not title:
            raise ValueError(f"'Titles' row {idx} ({title_id}) is missing title.")
        seen_ids.add(title_id)

        watch_entries = watch_by_title.get(title_id, [])
        is_free = _clean_bool(raw.get("free_to_watch")) or any(
            entry["access_type"].lower() in FREE_ACCESS_TYPES for entry in watch_entries
        )

        record: dict[str, Any] = {
            "title_id": title_id,
            "type": _clean_str(raw.get("type"), "Movie"),
            "title": title,
            "original_title": _clean_str(raw.get("original_title"), title),
            "language": _clean_str(raw.get("language"), "Unknown"),
            "industry": _clean_str(raw.get("industry"), "Unknown"),
            "origin_country": _clean_str(raw.get("origin_country"), "Unknown"),
            "release_year": _clean_int(raw.get("release_year")),
            "era": _clean_str(raw.get("era"), "Unknown"),
            "runtime_min": _clean_int(raw.get("runtime_min")),
            "length_bucket": _clean_str(raw.get("length_bucket")),
            "seasons": _clean_int(raw.get("seasons")),
            "episodes": _clean_int(raw.get("episodes")),
            "binge_hours": _clean_float(raw.get("binge_hours")),
            "status": _clean_str(raw.get("status")),
            "certification_in": _clean_str(raw.get("certification_in"), "Unknown"),
            "genres": _clean_str(raw.get("genres")),
            "keywords": _clean_str(raw.get("keywords")),
            "mood": _clean_str(raw.get("mood")),
            "themes": _clean_str(raw.get("themes")),
            "intensity": _clean_str(raw.get("intensity"), "Unknown"),
            "watch_with": _clean_str(raw.get("watch_with")),
            "content_notes": _clean_str(raw.get("content_notes")),
            "hook": _clean_str(raw.get("hook")),
            "overview": _clean_str(raw.get("overview")),
            "director_or_creator": _clean_str(raw.get("director_or_creator")),
            "top_cast": _clean_str(raw.get("top_cast")),
            "rating": _clean_float(raw.get("rating")),
            "vote_count": _clean_int(raw.get("vote_count")),
            "popularity": _clean_float(raw.get("popularity")),
            "streaming_in": _clean_str(raw.get("streaming_in")),
            "free_to_watch": is_free,
            "watch_page_url": _clean_str(raw.get("watch_page_url")),
            "poster_url": _clean_str(raw.get("poster_url")),
            "tmdb_url": _clean_str(raw.get("tmdb_url")),
            "imdb_url": _clean_str(raw.get("imdb_url")),
            "has_plot": _clean_bool(raw.get("has_plot"), default=bool(_clean_str(raw.get("overview")))),
            "search_text": _clean_str(raw.get("search_text")),
            "data_as_of": _clean_str(raw.get("data_as_of")),
            "where_to_watch": watch_entries,
        }
        cleaned.append(record)

    return cleaned


def _clean_kv_sheet(headers: list[str], rows: list[tuple[Any, ...]]) -> list[dict[str, str]]:
    """Convert Data dictionary or Sources and credits rows into clean dicts."""
    result: list[dict[str, str]] = []
    for row in rows:
        item = {col: _clean_str(val) for col, val in zip(headers, row)}
        if any(item.values()):
            result.append(item)
    return result


def load_and_clean_workbook(
    xlsx_path: Path = DEFAULT_XLSX_PATH,
    processed_dir: Path = DEFAULT_PROCESSED_DIR,
    expected_title_count: int = 3000,
) -> dict[str, Any]:
    """Load all sheets from movie_buddy_starter_3000.xlsx, validate, clean, and save to data/processed."""
    if not xlsx_path.exists():
        raise FileNotFoundError(f"Excel dataset not found at '{xlsx_path}'.")

    try:
        wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    except (zipfile.BadZipFile, InvalidFileException, OSError) as exc:
        raise ValueError(f"Failed to open Excel workbook '{xlsx_path}': {exc}") from exc

    try:
        missing_sheets = [s for s in REQUIRED_SHEETS if s not in wb.sheetnames]
        if missing_sheets:
            raise ValueError(f"Workbook '{xlsx_path}' is missing required sheets: {missing_sheets}")

        t_headers, t_rows = _read_sheet_rows(wb, "Titles")
        _validate_columns("Titles", t_headers, EXPECTED_TITLES_COLUMNS)

        w_headers, w_rows = _read_sheet_rows(wb, "Where to watch")
        _validate_columns("Where to watch", w_headers, EXPECTED_WATCH_COLUMNS)

        dd_headers, dd_rows = _read_sheet_rows(wb, "Data dictionary")
        sc_headers, sc_rows = _read_sheet_rows(wb, "Sources and credits")
    finally:
        wb.close()

    watch_cleaned = _clean_watch_rows(w_headers, w_rows)
    watch_by_title: dict[str, list[dict[str, str]]] = defaultdict(list)
    for entry in watch_cleaned:
        watch_by_title[entry["title_id"]].append(
            {
                "platform_group": entry["platform_group"],
                "access_type": entry["access_type"],
                "region": entry["region"],
                "as_of": entry["as_of"],
            }
        )

    titles_cleaned = _clean_title_rows(t_headers, t_rows, watch_by_title)
    if expected_title_count and len(titles_cleaned) != expected_title_count:
        raise ValueError(
            f"Expected {expected_title_count} title records in 'Titles', but loaded {len(titles_cleaned)}."
        )

    data_dictionary = _clean_kv_sheet(dd_headers, dd_rows)
    sources_credits = _clean_kv_sheet(sc_headers, sc_rows)

    processed_dir.mkdir(parents=True, exist_ok=True)
    (processed_dir / "titles_cleaned.jsonl").write_text(
        "\n".join(json.dumps(rec, ensure_ascii=False) for rec in titles_cleaned) + "\n",
        encoding="utf-8",
    )
    (processed_dir / "where_to_watch_cleaned.jsonl").write_text(
        "\n".join(json.dumps(rec, ensure_ascii=False) for rec in watch_cleaned) + "\n",
        encoding="utf-8",
    )
    (processed_dir / "data_dictionary.json").write_text(
        json.dumps(data_dictionary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (processed_dir / "sources_credits.json").write_text(
        json.dumps(sources_credits, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    return {
        "titles_count": len(titles_cleaned),
        "titles_columns": len(t_headers),
        "where_to_watch_count": len(watch_cleaned),
        "data_dictionary_count": len(data_dictionary),
        "sources_credits_count": len(sources_credits),
        "processed_dir": str(processed_dir),
    }


if __name__ == "__main__":
    summary = load_and_clean_workbook()
    print(json.dumps(summary, indent=2))
