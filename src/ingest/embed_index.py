"""Phase 3 indexing: embed chunks locally with FastEmbed BGE-small ONNX and persist to ChromaDB."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings
from fastembed import TextEmbedding

DEFAULT_CHUNKS_PATH = Path("data/processed/chunks.jsonl")
DEFAULT_CHROMA_DIR = Path("data/chroma")
DEFAULT_COLLECTION_NAME = "movie_buddy_titles"
EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"


def load_chunks(chunks_path: Path = DEFAULT_CHUNKS_PATH) -> list[dict[str, Any]]:
    """Load and validate Phase 2 chunks from JSONL."""
    if not chunks_path.exists():
        raise FileNotFoundError(
            f"Phase 2 chunks file not found at '{chunks_path}'. Run Phase 2 chunking first."
        )

    chunks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    with chunks_path.open("r", encoding="utf-8") as fh:
        for line_num, line in enumerate(fh, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            record = json.loads(stripped)
            chunk_id = str(record.get("id", "")).strip()
            document = str(record.get("document", "")).strip()
            metadata = record.get("metadata")
            if not chunk_id or not document or not isinstance(metadata, dict):
                raise ValueError(f"Invalid chunk record at line {line_num} in '{chunks_path}'.")
            if chunk_id in seen_ids:
                raise ValueError(f"Duplicate chunk id '{chunk_id}' at line {line_num} in '{chunks_path}'.")
            seen_ids.add(chunk_id)
            chunks.append({"id": chunk_id, "document": document, "metadata": metadata})

    if not chunks:
        raise ValueError(f"No chunks found in '{chunks_path}'.")
    return chunks


def get_embedding_model(model_name: str = EMBEDDING_MODEL_NAME) -> TextEmbedding:
    """Initialize local CPU FastEmbed ONNX model without PyTorch."""
    return TextEmbedding(model_name=model_name)


def embed_texts(
    texts: list[str],
    model: TextEmbedding | None = None,
    model_name: str = EMBEDDING_MODEL_NAME,
    batch_size: int = 64,
) -> list[list[float]]:
    """Embed texts locally on CPU using FastEmbed ONNX."""
    if not texts:
        return []
    embedder = model or get_embedding_model(model_name=model_name)
    return [vec.tolist() for vec in embedder.embed(texts, batch_size=batch_size)]


def get_chroma_client(chroma_dir: Path = DEFAULT_CHROMA_DIR) -> chromadb.PersistentClient:
    """Create a local persistent ChromaDB client with telemetry disabled."""
    chroma_dir.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=Settings(anonymized_telemetry=False),
    )


def index_chunks_to_chroma(
    chunks: list[dict[str, Any]],
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    model_name: str = EMBEDDING_MODEL_NAME,
    embed_batch_size: int = 64,
    upsert_batch_size: int = 250,
    reset_collection: bool = True,
) -> dict[str, Any]:
    """Embed all chunks and persist vectors + metadata into local ChromaDB."""
    if not chunks:
        raise ValueError("Cannot index an empty chunk list.")

    start = time.perf_counter()
    documents = [chunk["document"] for chunk in chunks]
    ids = [chunk["id"] for chunk in chunks]
    metadatas = [chunk["metadata"] for chunk in chunks]

    embedder = get_embedding_model(model_name=model_name)
    embeddings = embed_texts(documents, model=embedder, batch_size=embed_batch_size)
    embedding_dim = len(embeddings[0]) if embeddings else 0

    client = get_chroma_client(chroma_dir)
    if reset_collection:
        existing_names = {
            str(col) if isinstance(col, str) else col.name for col in client.list_collections()
        }
        if collection_name in existing_names:
            client.delete_collection(name=collection_name)

    collection = client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
    )

    for idx in range(0, len(chunks), upsert_batch_size):
        end = idx + upsert_batch_size
        collection.upsert(
            ids=ids[idx:end],
            embeddings=embeddings[idx:end],
            documents=documents[idx:end],
            metadatas=metadatas[idx:end],
        )

    elapsed = round(time.perf_counter() - start, 2)
    count = collection.count()
    return {
        "indexed_count": count,
        "embedding_dim": embedding_dim,
        "model_name": model_name,
        "collection_name": collection_name,
        "chroma_dir": str(chroma_dir),
        "elapsed_seconds": elapsed,
    }


def run_phase3_indexing(
    chunks_path: Path = DEFAULT_CHUNKS_PATH,
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    model_name: str = EMBEDDING_MODEL_NAME,
) -> dict[str, Any]:
    """Load Phase 2 chunks and build the persistent Phase 3 ChromaDB index."""
    chunks = load_chunks(chunks_path)
    return index_chunks_to_chroma(
        chunks=chunks,
        chroma_dir=chroma_dir,
        collection_name=collection_name,
        model_name=model_name,
        reset_collection=True,
    )


if __name__ == "__main__":
    summary = run_phase3_indexing()
    print(json.dumps(summary, indent=2))
