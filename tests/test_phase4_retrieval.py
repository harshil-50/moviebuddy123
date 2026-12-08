"""Phase 4 tests for deterministic filter parsing and hybrid ChromaDB retrieval."""

from src.app.retriever import parse_query, retrieve_titles
from src.ingest.embed_index import get_embedding_model


def test_parse_query_extracts_filters_and_negations():
    q = "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch, no violence"
    f = parse_query(q)
    assert set(f.languages) == {"Kannada", "Hindi"}
    assert f.max_runtime_minutes == 120
    assert f.is_free is True
    assert "violence" in f.avoid_terms
    assert "violence" not in f.vibe_query


def test_retrieve_kannada_or_hindi_under_2hrs_free():
    embedder = get_embedding_model()
    res = retrieve_titles(
        "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch",
        embedder=embedder,
    )
    assert res["no_match"] is False
    assert 1 <= len(res["picks"]) <= 5
    for p in res["picks"]:
        assert p["language"] in {"Kannada", "Hindi"}
        assert 0 < p["runtime_minutes"] <= 120
        assert any(w["access_type"] in {"free", "free with ads"} for w in p["where_to_watch"])
        assert 0.0 <= p["score"] <= 1.0


def test_retrieve_more_like_excludes_anchor():
    embedder = get_embedding_model()
    res = retrieve_titles("more like Iron Man", embedder=embedder)
    assert res["no_match"] is False
    assert len(res["picks"]) == 5
    assert all(p["title_id"] != "m_1726" for p in res["picks"])


def test_retrieve_impossible_filters_returns_no_match_with_suggestions():
    embedder = get_embedding_model()
    res = retrieve_titles(
        "Kannada movie from 1950 free to watch under 30 minutes",
        embedder=embedder,
    )
    assert res["no_match"] is True
    assert res["picks"] == []
    assert len(res["relax_suggestions"]) >= 1
