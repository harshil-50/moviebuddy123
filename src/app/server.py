"""Phase 7 web server: lightweight FastAPI app serving UI/index.html and /api/recommend."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from src.app.generator import generate_recommendations
from src.app.guardrails import check_input_guardrail, verify_output_guardrail
from src.app.retriever import retrieve_titles
from src.ingest.embed_index import get_embedding_model

UI_INDEX_PATH = Path("UI/index.html")


class RecommendRequest(BaseModel):
    query: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Pre-warm FastEmbed ONNX once at startup to keep warm latency < 5s and RAM < 512 MB."""
    app.state.embedder = get_embedding_model()
    yield


app = FastAPI(title="Movie Buddy", lifespan=lifespan)


@app.get("/")
def serve_ui() -> FileResponse:
    """Serve the single-page Movie Buddy UI."""
    return FileResponse(UI_INDEX_PATH)


@app.get("/health")
def health() -> dict[str, str]:
    """Health check endpoint for Render."""
    return {"status": "ok"}


@app.post("/api/recommend")
def recommend(payload: RecommendRequest) -> dict[str, Any]:
    """Run input guardrails -> ChromaDB retrieval -> Groq generation -> output guardrails."""
    query = payload.query
    guard = check_input_guardrail(query)
    if not guard["allowed"]:
        return {
            "query": query,
            "allowed": False,
            "guardrail_blocked": True,
            "reason": guard["reason"],
            "no_match": True,
            "message": guard["message"],
            "relax_suggestions": [],
            "picks": [],
        }

    embedder = getattr(app.state, "embedder", None) or get_embedding_model()
    retrieval = retrieve_titles(query, top_k=5, embedder=embedder)
    generated = generate_recommendations(query, retrieval)
    verified = verify_output_guardrail(generated, retrieval.get("picks", []))

    return {
        "query": query,
        "allowed": True,
        "guardrail_blocked": False,
        "reason": "ok",
        "no_match": verified.get("no_match", False),
        "message": verified.get("message", ""),
        "relax_suggestions": verified.get("relax_suggestions", []),
        "picks": verified.get("picks", []),
    }
