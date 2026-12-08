"""Phase 3 tests for FastEmbed BGE-small ONNX + persistent ChromaDB in data/chroma."""

import importlib.util
from pathlib import Path

from src.ingest.embed_index import (
    DEFAULT_CHROMA_DIR,
    DEFAULT_COLLECTION_NAME,
    EMBEDDING_MODEL_NAME,
    embed_texts,
    get_chroma_client,
    index_chunks_to_chroma,
)


def test_index_chunks_idempotent_and_persistent(tmp_path):
    sample_chunks = [
        {
            "id": "m_1",
            "document": "Title: Hostel Days (2020)\nFormat: movie\nLanguage: Kannada\nMood: Lighthearted\nThemes: Friendship\nOverview: College friends road trip.",
            "metadata": {"title_id": "m_1", "title": "Hostel Days", "language": "Kannada", "is_free": True},
        },
        {
            "id": "m_2",
            "document": "Title: Dark Thriller (2022)\nFormat: movie\nLanguage: Hindi\nMood: Tense\nThemes: Crime\nOverview: Detective investigates mystery.",
            "metadata": {"title_id": "m_2", "title": "Dark Thriller", "language": "Hindi", "is_free": False},
        },
    ]

    first = index_chunks_to_chroma(sample_chunks, chroma_dir=tmp_path, collection_name="test_col")
    second = index_chunks_to_chroma(sample_chunks, chroma_dir=tmp_path, collection_name="test_col")

    assert first["indexed_count"] == 2
    assert second["indexed_count"] == 2
    assert second["embedding_dim"] == 384

    fresh_client = get_chroma_client(tmp_path)
    col = fresh_client.get_collection("test_col")
    assert col.count() == 2

    q_vec = embed_texts(["lighthearted kannada college friendship"])[0]
    res = col.query(query_embeddings=[q_vec], n_results=1, where={"language": "Kannada"})
    assert res["ids"][0] == ["m_1"]
    assert res["metadatas"][0][0]["title"] == "Hostel Days"


def test_real_data_chroma_index_and_queries():
    assert importlib.util.find_spec("torch") is None
    assert importlib.util.find_spec("sentence_transformers") is None
    assert Path(DEFAULT_CHROMA_DIR).is_dir()

    client = get_chroma_client(DEFAULT_CHROMA_DIR)
    col = client.get_collection(DEFAULT_COLLECTION_NAME)
    assert col.count() == 3000

    q_vec = embed_texts(["lighthearted Kannada friendship movie"], model_name=EMBEDDING_MODEL_NAME)[0]
    assert len(q_vec) == 384

    kannada_res = col.query(
        query_embeddings=[q_vec],
        n_results=3,
        where={"language": "Kannada"},
        include=["metadatas", "documents", "distances"],
    )
    assert len(kannada_res["ids"][0]) == 3
    for meta in kannada_res["metadatas"][0]:
        assert meta["language"] == "Kannada"
        assert meta["title_id"]
        assert meta["title"]
        assert meta["certificate"] != ""
        assert meta["tmdb_link"]

    free_res = col.query(
        query_embeddings=[q_vec],
        n_results=3,
        where={"is_free": True},
        include=["metadatas"],
    )
    assert len(free_res["ids"][0]) == 3
    assert all(m["is_free"] is True for m in free_res["metadatas"][0])
