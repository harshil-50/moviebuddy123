"""Phase 5 tests for Groq generation (openai/gpt-oss-20b, temp=0.2, max_tokens=500)."""

import json
from types import SimpleNamespace

from src.app.generator import (
    DEFAULT_GROQ_MODEL,
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    SYSTEM_PROMPT,
    generate_recommendations,
)
from src.app.retriever import retrieve_titles
from src.ingest.embed_index import get_embedding_model


class _MockGroqClient:
    def __init__(self, reply_json: dict):
        self.reply_json = reply_json
        self.last_kwargs = None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.last_kwargs = kwargs
        msg = SimpleNamespace(content=json.dumps(self.reply_json))
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def test_system_prompt_and_defaults():
    assert DEFAULT_GROQ_MODEL == "openai/gpt-oss-20b"
    assert DEFAULT_TEMPERATURE == 0.2
    assert DEFAULT_MAX_TOKENS == 500
    assert "RETRIEVED_TITLES" in SYSTEM_PROMPT
    assert "NO SPOILERS" in SYSTEM_PROMPT
    assert "ANTI-PIRACY" in SYSTEM_PROMPT


def test_scenario_1_grounded_retrieval_plus_groq_generation():
    embedder = get_embedding_model()
    query = "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"
    retrieval = retrieve_titles(query, top_k=5, embedder=embedder)
    assert retrieval["no_match"] is False

    mock_reply = {
        "picks": [
            {"title_id": p["title_id"], "why_it_matches": f"Lighthearted match for {p['title']}."}
            for p in retrieval["picks"]
        ]
    }
    mock_client = _MockGroqClient(mock_reply)
    result = generate_recommendations(query, retrieval, client=mock_client)

    assert mock_client.last_kwargs["model"] == "openai/gpt-oss-20b"
    assert mock_client.last_kwargs["temperature"] == 0.2
    assert mock_client.last_kwargs["max_tokens"] == 500
    assert result["no_match"] is False
    assert 1 <= len(result["picks"]) <= 5
    for p in result["picks"]:
        assert p["why_it_matches"]
        assert p["tmdb_link"]
        assert isinstance(p["where_to_watch"], list)


def test_scenario_2_no_match_skips_llm_and_returns_relax_suggestions():
    embedder = get_embedding_model()
    query = "Kannada movie from 1950 free to watch under 30 minutes"
    retrieval = retrieve_titles(query, top_k=5, embedder=embedder)
    mock_client = _MockGroqClient({"picks": []})

    result = generate_recommendations(query, retrieval, client=mock_client)
    assert result["no_match"] is True
    assert result["picks"] == []
    assert len(result["relax_suggestions"]) >= 1
    assert mock_client.last_kwargs is None
