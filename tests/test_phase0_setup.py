"""Phase 0 smoke tests: workspace layout, free stack imports, and memory constraints."""

import importlib
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_python_version():
    assert sys.version_info[:2] == (3, 11), f"Expected Python 3.11, got {sys.version}"


def test_required_directories_exist():
    for rel in ("src/ingest", "src/app", "tests", "chroma_db", "docs"):
        assert (ROOT / rel).is_dir(), f"Missing directory: {rel}"


def test_gitignore_hides_env():
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    lines = [line.strip() for line in gitignore.splitlines() if line.strip() and not line.strip().startswith("#")]
    assert ".env" in lines, ".gitignore must contain .env"
    assert "!.env.example" in lines, ".gitignore should keep .env.example visible"


def test_free_dependencies_importable():
    for module_name in ("openpyxl", "fastembed", "chromadb", "groq", "dotenv", "fastapi", "uvicorn", "pytest"):
        mod = importlib.import_module(module_name)
        assert mod is not None


def test_no_heavy_ml_packages_installed():
    for forbidden in ("torch", "sentence_transformers"):
        assert importlib.util.find_spec(forbidden) is None, f"Forbidden heavy dependency found: {forbidden}"


def test_fastembed_onnx_smoke():
    from fastembed import TextEmbedding

    model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
    vectors = list(model.embed(["lighthearted Kannada friendship movie under 2 hours"]))
    assert len(vectors) == 1
    assert len(vectors[0]) == 384


def test_groq_client_initialization():
    from groq import Groq

    client = Groq(api_key="dummy-smoke-key")
    assert client is not None
