"""
Embedding provider abstraction with chunking, storage, and duplicate detection.

HNSW index chosen over ivfflat:
- Better recall at comparable speed
- No need to run VACUUM or retrain after inserts
- Available in pgvector ≥0.5.0
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import List, Optional, Tuple

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.models.models import Embedding

logger = get_logger(__name__)


# ── Chunking ────────────────────────────────────────────────────────
def chunk_text(content: str, chunk_size: int = 0, chunk_overlap: int = 0) -> List[str]:
    """Split text into overlapping chunks."""
    cs = chunk_size or settings.CHUNK_SIZE
    co = chunk_overlap or settings.CHUNK_OVERLAP
    if len(content) <= cs:
        return [content]
    chunks: list[str] = []
    start = 0
    while start < len(content):
        end = start + cs
        chunks.append(content[start:end])
        start += cs - co
    return chunks


def _read_workspace_text(workspace: Path) -> str:
    """Concatenate readable text files from workspace for embedding."""
    parts: list[str] = []
    text_extensions = {".py", ".js", ".ts", ".java", ".go", ".rs", ".rb", ".md", ".txt", ".yaml", ".yml", ".json", ".toml", ".cfg", ".ini", ".sh"}
    for fpath in sorted(workspace.rglob("*")):
        if fpath.is_file() and fpath.suffix.lower() in text_extensions and fpath.stat().st_size < 500_000:
            try:
                parts.append(f"--- {fpath.relative_to(workspace)} ---\n{fpath.read_text(errors='ignore')}")
            except Exception:
                continue
    return "\n\n".join(parts)


# ── Provider Abstraction ────────────────────────────────────────────
class EmbeddingProvider:
    """Abstract base for embedding generation."""

    async def embed(self, texts: List[str]) -> List[List[float]]:
        raise NotImplementedError


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """OpenAI / compatible embedding API."""

    def __init__(self):
        import httpx
        self._client = httpx.AsyncClient(timeout=60.0)
        self._url = settings.OPENAI_BASE_URL or "https://api.openai.com/v1"
        self._model = settings.EMBEDDING_MODEL_NAME

    async def embed(self, texts: List[str]) -> List[List[float]]:
        headers = {
            "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
            "Content-Type": "application/json",
        }
        payload = {"input": texts, "model": self._model}
        resp = await self._client.post(f"{self._url}/embeddings", json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        return [item["embedding"] for item in sorted(data["data"], key=lambda x: x["index"])]


class LocalEmbeddingProvider(EmbeddingProvider):
    """Local sentence-transformers model (fallback)."""

    def __init__(self):
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(settings.EMBEDDING_MODEL_NAME)

    async def embed(self, texts: List[str]) -> List[List[float]]:
        self._load()
        vectors = self._model.encode(texts, show_progress_bar=False)
        return [v.tolist() for v in vectors]


def get_embedding_provider() -> EmbeddingProvider:
    if settings.EMBEDDING_PROVIDER == "openai":
        return OpenAIEmbeddingProvider()
    return LocalEmbeddingProvider()


# ── Store Embeddings ────────────────────────────────────────────────
async def generate_and_store_embeddings(
    db: AsyncSession,
    solution_id: uuid.UUID,
    workspace: Path,
) -> None:
    """Generate embeddings for solution text chunks and store in DB."""
    content = _read_workspace_text(workspace)
    if not content:
        logger.warning("No textual content found for embedding: solution=%s", solution_id)
        return

    chunks = chunk_text(content)
    provider = get_embedding_provider()

    try:
        vectors = await provider.embed(chunks)
    except Exception as e:
        logger.error("Embedding generation failed: %s", str(e))
        return

    for idx, (chunk, vec) in enumerate(zip(chunks, vectors)):
        emb = Embedding(
            solution_id=solution_id,
            chunk_index=idx,
            chunk_text=chunk[:2000],  # store preview
            vector=vec,
        )
        db.add(emb)

    await db.flush()
    logger.info("Stored %d embedding chunks for solution=%s", len(chunks), solution_id)


# ── Duplicate Detection ─────────────────────────────────────────────
async def check_duplicates(
    db: AsyncSession,
    solution_id: uuid.UUID,
    workspace: Path,
) -> Tuple[float, Optional[uuid.UUID]]:
    """
    Check incoming solution against existing approved solutions.
    Returns (max_similarity, matched_solution_id | None).

    SQL uses pgvector cosine distance: 1 - (v1 <=> v2) = cosine_similarity
    """
    content = _read_workspace_text(workspace)
    if not content:
        return 0.0, None

    chunks = chunk_text(content)
    provider = get_embedding_provider()

    try:
        vectors = await provider.embed(chunks[:5])  # Use first 5 chunks for speed
    except Exception as e:
        logger.error("Duplicate check embedding failed: %s", str(e))
        return 0.0, None

    max_sim = 0.0
    matched_id: Optional[uuid.UUID] = None

    for vec in vectors:
        vec_str = "[" + ",".join(str(x) for x in vec) + "]"
        query = text("""
            SELECT e.solution_id,
                   1 - (e.vector <=> :qvec::vector) AS similarity
            FROM embeddings e
            JOIN solutions s ON s.id = e.solution_id
            WHERE s.status = 'APPROVED'
              AND e.solution_id != :sid
            ORDER BY e.vector <=> :qvec::vector
            LIMIT 5
        """)
        result = await db.execute(query, {"qvec": vec_str, "sid": solution_id})
        for row in result.fetchall():
            sim = float(row[1])
            if sim > max_sim:
                max_sim = sim
                matched_id = row[0]

    return round(max_sim, 4), matched_id
