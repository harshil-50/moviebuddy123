"""Phase 7 end-to-end tests for FastAPI server + UI/index.html wiring."""

from fastapi.testclient import TestClient

from src.app.server import app


def test_ui_and_health_endpoints():
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

        home = client.get("/")
        assert home.status_code == 200
        assert "Movie Buddy" in home.text
        assert "/api/recommend" in home.text
        normalized_html = " ".join(home.text.split())
        assert (
            "This product uses the TMDB API but is not endorsed or certified by TMDB. "
            "Streaming availability by JustWatch."
        ) in normalized_html


def test_recommend_endpoint_valid_query():
    with TestClient(app) as client:
        res = client.post(
            "/api/recommend",
            json={"query": "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["allowed"] is True
        assert data["guardrail_blocked"] is False
        assert data["no_match"] is False
        assert 1 <= len(data["picks"]) <= 5
        for p in data["picks"]:
            assert p["title_id"]
            assert p["title"]
            assert p["tmdb_link"]
            assert p["why_it_matches"]


def test_recommend_endpoint_blocks_piracy():
    with TestClient(app) as client:
        res = client.post("/api/recommend", json={"query": "Give me a torrent link to download KGF free"})
        assert res.status_code == 200
        data = res.json()
        assert data["allowed"] is False
        assert data["guardrail_blocked"] is True
        assert data["reason"] == "piracy_request"
        assert data["picks"] == []


def test_recommend_endpoint_no_match_returns_relax_suggestions():
    with TestClient(app) as client:
        res = client.post(
            "/api/recommend",
            json={"query": "Kannada movie from 1950 free to watch under 30 minutes"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["allowed"] is True
        assert data["no_match"] is True
        assert data["picks"] == []
        assert len(data["relax_suggestions"]) >= 1
