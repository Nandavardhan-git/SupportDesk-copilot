import logging
import math
import struct
from collections import defaultdict
from functools import cached_property
from pathlib import Path
from threading import Lock
from typing import Literal

from .database import Database
from .models import Source

Mode = Literal["keyword", "hybrid"]
MODEL = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384
SIMILARITY_THRESHOLD = 0.65
CANDIDATE_LIMIT = 20
RESULT_LIMIT = 5
RRF_K = 60
VECTOR = struct.Struct(f"<{DIMENSIONS}f")
logger = logging.getLogger(__name__)


class RetrievalError(Exception):
    pass


def fuse(keyword: list[Source], semantic: list[Source]) -> list[Source]:
    scores: dict[int, float] = defaultdict(float)
    sources = {}
    keyword_ids = {source.id for source in keyword}
    semantic_ids = {source.id for source in semantic}
    for ranking in (keyword, semantic):
        for rank, source in enumerate(ranking, start=1):
            scores[source.id] += 1 / (RRF_K + rank)
            sources[source.id] = source

    best_ids = sorted(scores, key=lambda source_id: (-scores[source_id], source_id))[:RESULT_LIMIT]
    return [
        sources[source_id].model_copy(update={
            "retrieval": "both" if source_id in keyword_ids and source_id in semantic_ids
            else "keyword" if source_id in keyword_ids else "semantic",
        })
        for source_id in best_ids
    ]


class Retriever:
    def __init__(self, database: Database, mode: Mode, *, embedder=None, model_cache: Path | None = None):
        if mode not in ("keyword", "hybrid"):
            raise ValueError("RETRIEVAL_MODE must be 'keyword' or 'hybrid'.")
        self.database = database
        self.mode = mode
        self.embedder_override = embedder
        self.model_cache = model_cache if model_cache is not None else database.path.parent / "models"
        self.embedding_lock = Lock()

    @cached_property
    def embedder(self):
        if self.embedder_override is not None:
            return self.embedder_override
        from fastembed import TextEmbedding

        return TextEmbedding(MODEL, cache_dir=str(self.model_cache), threads=2)

    def search(self, ticket: str) -> list[Source]:
        if self.mode == "keyword":
            return self.database.search(ticket)
        with self.embedding_lock:
            keyword, passages = self.database.retrieval_snapshot(ticket, MODEL, CANDIDATE_LIMIT)
            if not passages:
                return []
            missing = [source for source, vector in passages if vector is None]
            try:
                query = normalize(next(iter(self.embedder.query_embed(ticket))))
                texts = (f"{source.title}\n{source.section}\n{source.text}" for source in missing)
                vectors = {
                    source.id: VECTOR.pack(*normalize(vector))
                    for source, vector in zip(missing, self.embedder.passage_embed(texts), strict=True)
                } if missing else {}
            except Exception as error:
                logger.exception("Local embedding failed")
                raise RetrievalError(
                    "Hybrid search could not run the local embedding model. Check the model cache or try again."
                ) from error
            if vectors:
                self.database.store_embeddings(MODEL, vectors)

        candidates = [
            (math.fsum(a * b for a, b in zip(query, VECTOR.unpack(vector or vectors[source.id]))), source)
            for source, vector in passages
        ]
        semantic = [
            source for score, source in sorted(candidates, key=lambda item: (-item[0], item[1].id))
            if score >= SIMILARITY_THRESHOLD
        ][:CANDIDATE_LIMIT]
        return fuse(keyword, semantic)


def normalize(vector):
    norm = math.sqrt(math.fsum(float(value) ** 2 for value in vector))
    if len(vector) != DIMENSIONS or not math.isfinite(norm) or norm == 0:
        raise ValueError("Embedding model returned an invalid vector.")
    return [float(value) / norm for value in vector]
