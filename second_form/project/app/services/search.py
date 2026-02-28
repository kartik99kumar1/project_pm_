"""
Hybrid search: keyword (PostgreSQL FTS) + semantic (pgvector) with weighted merge.
"""
from __future__ import annotations

import uuid
from typing import List, Optional

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums import SolutionStatus
from app.core.logging import get_logger
from app.models.models import Embedding, Solution, SolutionGraph
from app.schemas.schemas import SearchRequest, SearchResponse, SearchResultItem
from app.services.embeddings import get_embedding_provider

logger = get_logger(__name__)


async def _keyword_search(
    db: AsyncSession,
    query: str,
    filters: dict,
    limit: int = 100,
) -> List[tuple]:
    """
    Full-text search using PostgreSQL tsvector.
    Returns list of (solution_id, title, domain, rank).
    """
    tsquery = func.plainto_tsquery("english", query)

    stmt = (
        select(
            Solution.id,
            Solution.title,
            Solution.domain,
            func.ts_rank(text("solutions.search_vector"), tsquery).label("rank"),
        )
        .where(
            Solution.status == SolutionStatus.APPROVED,
            text("solutions.search_vector @@ plainto_tsquery('english', :q)"),
        )
    )

    # Apply filters
    if filters.get("domain"):
        stmt = stmt.where(Solution.domain == filters["domain"])
    if filters.get("date_from"):
        stmt = stmt.where(Solution.created_at >= filters["date_from"])
    if filters.get("date_to"):
        stmt = stmt.where(Solution.created_at <= filters["date_to"])

    stmt = stmt.order_by(text("rank DESC")).limit(limit)
    result = await db.execute(stmt, {"q": query})
    return result.fetchall()


async def _semantic_search(
    db: AsyncSession,
    query: str,
    filters: dict,
    limit: int = 100,
) -> List[tuple]:
    """
    Semantic search using pgvector cosine similarity.
    Returns list of (solution_id, title, domain, similarity, chunk_text).
    """
    provider = get_embedding_provider()
    try:
        vectors = await provider.embed([query])
    except Exception as e:
        logger.error("Embedding for search query failed: %s", str(e))
        return []

    vec_str = "[" + ",".join(str(x) for x in vectors[0]) + "]"

    # Build filter clauses
    filter_sql = "AND s.status = 'APPROVED'"
    params = {"qvec": vec_str, "lim": limit}

    if filters.get("domain"):
        filter_sql += " AND s.domain = :domain"
        params["domain"] = filters["domain"]
    if filters.get("date_from"):
        filter_sql += " AND s.created_at >= :date_from"
        params["date_from"] = filters["date_from"]
    if filters.get("date_to"):
        filter_sql += " AND s.created_at <= :date_to"
        params["date_to"] = filters["date_to"]

    sql = text(f"""
        SELECT DISTINCT ON (s.id)
            s.id,
            s.title,
            s.domain,
            1 - (e.vector <=> :qvec::vector) AS similarity,
            e.chunk_text
        FROM embeddings e
        JOIN solutions s ON s.id = e.solution_id
        WHERE 1=1 {filter_sql}
        ORDER BY s.id, similarity DESC
        LIMIT :lim
    """)

    result = await db.execute(sql, params)
    return result.fetchall()


def _normalize_scores(items: list[tuple], score_idx: int) -> list[tuple]:
    """Min-max normalize scores to [0, 1]."""
    if not items:
        return items
    scores = [row[score_idx] for row in items]
    min_s, max_s = min(scores), max(scores)
    rng = max_s - min_s if max_s != min_s else 1.0
    normalized = []
    for row in items:
        row_list = list(row)
        row_list[score_idx] = (row_list[score_idx] - min_s) / rng
        normalized.append(tuple(row_list))
    return normalized


async def hybrid_search(db: AsyncSession, params: SearchRequest) -> SearchResponse:
    """
    Execute hybrid search: keyword + semantic, weighted merge, ranked.
    """
    filters = {
        "domain": params.domain,
        "date_from": params.date_from,
        "date_to": params.date_to,
    }

    # Also filter by graph metadata if provided
    # (language, framework, tags handled via join)

    keyword_results: list[tuple] = []
    semantic_results: list[tuple] = []

    if params.mode in ("keyword", "hybrid"):
        keyword_results = await _keyword_search(db, params.query, filters)

    if params.mode in ("semantic", "hybrid"):
        semantic_results = await _semantic_search(db, params.query, filters)

    # Normalize
    if keyword_results:
        keyword_results = _normalize_scores(keyword_results, 3)
    if semantic_results:
        semantic_results = _normalize_scores(semantic_results, 3)

    # Merge with weighted scoring
    score_map: dict[uuid.UUID, dict] = {}

    kw = params.keyword_weight
    sw = params.semantic_weight

    for row in keyword_results:
        sid = row[0]
        score_map[sid] = {
            "solution_id": sid,
            "title": row[1],
            "domain": row[2],
            "score": row[3] * kw,
            "matched_text": None,
        }

    for row in semantic_results:
        sid = row[0]
        chunk_text = row[4] if len(row) > 4 else None
        if sid in score_map:
            score_map[sid]["score"] += row[3] * sw
            if chunk_text:
                score_map[sid]["matched_text"] = chunk_text[:200]
        else:
            score_map[sid] = {
                "solution_id": sid,
                "title": row[1],
                "domain": row[2],
                "score": row[3] * sw,
                "matched_text": chunk_text[:200] if chunk_text else None,
            }

    # Sort
    all_items = sorted(score_map.values(), key=lambda x: x["score"], reverse=True)

    # Pagination
    total = len(all_items)
    start = (params.page - 1) * params.page_size
    end = start + params.page_size
    page_items = all_items[start:end]

    return SearchResponse(
        items=[SearchResultItem(**item) for item in page_items],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )
