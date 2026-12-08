"""Phase 2 unit tests for 1-chunk-per-title builder and metadata constraints."""

import json
import pytest

from src.ingest.chunker import (
    MAX_EMBED_CHARS,
    chunk_dataset,
    chunk_title_record,
    run_phase2_chunking,
)


def _sample_record(**overrides):
    base = {
        "id": "tmdb-101",
        "title": "Sample Friendship Film",
        "format": "movie",
        "language": "Kannada",
        "year": 2019,
        "runtime_minutes": 112,
        "seasons": None,
        "certificate": "",
        "mood": ["lighthearted", "warm"],
        "themes": ["friendship", "college"],
        "intensity": "low",
        "rating": 8.1,
        "content_tags": ["mild language"],
        "one_line_hook": "Three hostel friends take a chaotic road trip before graduation.",
        "overview": "A breezy coming-of-age story set across Karnataka.",
        "tmdb_link": "https://www.themoviedb.org/movie/101",
        "where_to_watch": [
            {"platform_group": "YouTube", "access_type": "free", "checked_date": "2026-12-01"},
            {"platform_group": "Amazon Prime Video", "access_type": "subscription", "checked_date": "2026-12-01"},
        ],
    }
    base.update(overrides)
    return base


def test_chunk_uses_scalar_metadata_and_unknown_certificate():
    chunk = chunk_title_record(_sample_record())
    meta = chunk["metadata"]

    assert chunk["id"] == "tmdb-101"
    assert meta["certificate"] == "Unknown"
    assert meta["is_free"] is True
    assert meta["platform_groups"] == "|YouTube|Amazon Prime Video|"
    assert meta["seasons"] == 0
    assert meta["runtime_minutes"] == 112

    for key, val in meta.items():
        assert isinstance(val, (str, int, float, bool)), f"Invalid Chroma metadata type for {key}: {type(val)}"

    watch = json.loads(meta["where_to_watch_json"])
    assert len(watch) == 2
    assert watch[0]["platform_group"] == "YouTube"


def test_semantic_document_excludes_watch_boilerplate_and_caps_length():
    long_overview = "friendship " * 400
    chunk = chunk_title_record(_sample_record(overview=long_overview))
    doc = chunk["document"]

    assert len(doc) <= MAX_EMBED_CHARS
    assert "Sample Friendship Film" in doc
    assert "Kannada" in doc
    assert "https://www.themoviedb.org" not in doc
    assert "checked_date" not in doc


def test_chunk_dataset_deduplicates_titles():
    records = [_sample_record(id="tmdb-1"), _sample_record(id="tmdb-1"), _sample_record(id="tmdb-2", title="Second")]
    chunks = chunk_dataset(records)
    assert [c["id"] for c in chunks] == ["tmdb-1", "tmdb-2"]


def test_run_phase2_chunking_errors_cleanly_without_phase1_output(tmp_path):
    with pytest.raises(FileNotFoundError, match="Phase 1 cleaned data not found"):
        run_phase2_chunking(processed_dir=tmp_path)


def test_run_phase2_chunking_writes_jsonl_when_cleaned_data_exists(tmp_path):
    cleaned = [
        _sample_record(id="tmdb-1", title="Movie One"),
        _sample_record(id="tmdb-2", title="Series Two", format="series", runtime_minutes=None, seasons=2, where_to_watch=[]),
    ]
    (tmp_path / "titles_cleaned.jsonl").write_text(
        "\n".join(json.dumps(r) for r in cleaned),
        encoding="utf-8",
    )

    chunks = run_phase2_chunking(processed_dir=tmp_path)
    out_file = tmp_path / "chunks.jsonl"
    assert len(chunks) == 2
    assert out_file.exists()
    lines = [json.loads(line) for line in out_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[1]["metadata"]["seasons"] == 2
    assert lines[1]["metadata"]["is_free"] is False


def test_chunk_preserves_39_column_schema_fields():
    real_style = {
        "title_id": "m_999",
        "type": "Movie",
        "title": "Real Schema Movie",
        "original_title": "Real Schema Movie",
        "language": "Kannada",
        "industry": "Sandalwood",
        "origin_country": "IN",
        "release_year": 2021,
        "era": "2020s",
        "runtime_min": 118,
        "length_bucket": "1.5 to 2 hrs",
        "seasons": None,
        "episodes": None,
        "binge_hours": None,
        "status": "",
        "certification_in": "",
        "genres": "Drama, Comedy",
        "keywords": "friendship, road trip",
        "mood": "Feel good",
        "themes": "Friendship",
        "intensity": "Light",
        "watch_with": "Friends",
        "content_notes": "",
        "hook": "Two friends hit the highway.",
        "overview": "A lighthearted Kannada drama.",
        "director_or_creator": "Test Director",
        "top_cast": "Actor A, Actor B",
        "rating": 8.4,
        "vote_count": 500,
        "popularity": 12.5,
        "streaming_in": "YouTube",
        "free_to_watch": False,
        "watch_page_url": "https://www.themoviedb.org/movie/999/watch?locale=IN",
        "poster_url": "https://image.tmdb.org/t/p/w342/sample.jpg",
        "tmdb_url": "https://www.themoviedb.org/movie/999",
        "imdb_url": "https://www.imdb.com/title/tt0000999/",
        "has_plot": True,
        "search_text": "Real Schema Movie",
        "data_as_of": "2026-11-21",
        "where_to_watch": [
            {"platform_group": "YouTube", "access_type": "Free with ads", "region": "IN", "as_of": "2026-11-21"}
        ],
    }

    chunk = chunk_title_record(real_style)
    meta = chunk["metadata"]
    assert chunk["id"] == "m_999"
    assert meta["title_id"] == "m_999"
    assert meta["year"] == 2021
    assert meta["runtime_minutes"] == 118
    assert meta["certificate"] == "Unknown"
    assert meta["is_free"] is True
    assert meta["top_cast"] == "Actor A, Actor B"
    assert meta["rating"] == 8.4
    assert "Real Schema Movie (2021)" in chunk["document"]
    assert "Drama, Comedy" in chunk["document"]
    assert "Actor A, Actor B" in chunk["document"]
    assert "8.4/10" in chunk["document"]
    assert "YouTube" in chunk["document"]


def test_real_processed_chunks_jsonl_integrity():
    from pathlib import Path

    chunks_path = Path("data/processed/chunks.jsonl")
    assert chunks_path.exists(), "Expected data/processed/chunks.jsonl to exist"
    chunks = [json.loads(line) for line in chunks_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(chunks) == 3000
    assert len({c["id"] for c in chunks}) == 3000
    assert all(c["document"].strip() for c in chunks)
    assert all(c["metadata"]["certificate"] != "" for c in chunks)
    assert all(
        isinstance(val, (str, int, float, bool))
        for c in chunks
        for val in c["metadata"].values()
    )
