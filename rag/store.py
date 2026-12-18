"""Vector stores with hybrid (keyword + vector) search: Azure AI Search or Chroma + BM25 (local)."""
from __future__ import annotations

import re
import threading
from functools import lru_cache
from typing import Any

from common.config import get_settings
from common.embeddings import embedding_dim, get_embeddings

FIELDS = ("source", "title", "url", "topic", "language", "cwe_id", "owasp_id", "rule_id", "mandatory", "repo",
          "fingerprint", "concept")
_TOK = re.compile(r"[a-z0-9_]+")


def _tokens(text: str) -> list[str]:
    return _TOK.findall(text.lower())


_CREATE_LOCK = threading.RLock()  # Chroma's client/system cache is not safe to initialise concurrently


class ChromaStore:
    """Local store: Chroma for vectors, rank-bm25 for keywords, reciprocal-rank fusion for hybrid."""

    def __init__(self, index: str) -> None:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        from common.embeddings import HashingEmbeddings

        self.index = index
        # One collection per embedding model: vectors of different models (and dimensions) must never mix, e.g.
        # offline hashing vectors next to Azure OpenAI's 1536-d ones (Azure model + local Chroma). Empty collections
        # are filled by rag.ingest.ensure_ingested.
        emb = get_embeddings()
        collection = index if isinstance(emb, HashingEmbeddings) else f"{index}-{get_settings().embed_deployment}"
        with _CREATE_LOCK:
            client = chromadb.PersistentClient(path=str(get_settings().chroma_dir),
                                               settings=ChromaSettings(anonymized_telemetry=False))
            self.col = client.get_or_create_collection(collection, metadata={"hnsw:space": "cosine"})
        self._bm25_cache: tuple[int, Any, list[dict]] | None = None
        self._lock = threading.Lock()

    def reset(self) -> None:
        ids = self.col.get(include=[])["ids"]
        if ids:
            self.col.delete(ids=ids)
        self._bm25_cache = None

    def upsert(self, docs: list[dict]) -> None:
        if not docs:
            return
        vecs = get_embeddings().embed_documents([d["content"] for d in docs])
        metas = [{k: ("" if d.get(k) is None else d.get(k)) for k in FIELDS} for d in docs]
        for i in range(0, len(docs), 200):
            self.col.upsert(ids=[d["id"] for d in docs[i:i + 200]], embeddings=vecs[i:i + 200],
                            documents=[d["content"] for d in docs[i:i + 200]], metadatas=metas[i:i + 200])
        self._bm25_cache = None

    def count(self) -> int:
        return self.col.count()

    @staticmethod
    def _match(meta: dict, filters: dict) -> bool:
        for k, v in filters.items():
            if v is None:
                continue
            if isinstance(v, (list, tuple, set)):
                if meta.get(k) not in v:
                    return False
            elif meta.get(k) != v:
                return False
        return True

    def _bm25(self):  # noqa: ANN202
        from rank_bm25 import BM25Okapi

        with self._lock:
            n = self.col.count()
            if self._bm25_cache is None or self._bm25_cache[0] != n:
                data = self.col.get(include=["documents", "metadatas"])
                rows = [{"id": i, "content": d, **m} for i, d, m in zip(data["ids"], data["documents"],
                                                                        data["metadatas"], strict=False)]
                bm = BM25Okapi([_tokens(r["content"]) for r in rows]) if rows else None
                self._bm25_cache = (n, bm, rows)
            return self._bm25_cache[1], self._bm25_cache[2]

    def hybrid_search(self, query: str, k: int = 5, filters: dict | None = None) -> list[dict]:
        filters = filters or {}
        if self.col.count() == 0:
            return []
        bm, rows = self._bm25()
        allowed = [i for i, r in enumerate(rows) if self._match(r, filters)]
        if not allowed:
            return []
        scores = bm.get_scores(_tokens(query)) if bm else [0.0] * len(rows)
        kw_rank = sorted(allowed, key=lambda i: -scores[i])[:30]
        res = self.col.query(query_embeddings=[get_embeddings().embed_query(query)], n_results=min(30, len(rows)),
                             include=["distances"])
        id_pos = {r["id"]: i for i, r in enumerate(rows)}
        vec_rank = [id_pos[i] for i in res["ids"][0] if i in id_pos and id_pos[i] in set(allowed)]
        fused: dict[int, float] = {}
        for rank_list in (kw_rank, vec_rank):
            for pos, idx in enumerate(rank_list):
                fused[idx] = fused.get(idx, 0.0) + 1.0 / (60 + pos + 1)
        best = sorted(fused, key=lambda i: -fused[i])[:k]
        return [{**rows[i], "score": round(fused[i], 5)} for i in best]


class AzureSearchStore:
    def __init__(self, index: str) -> None:
        from azure.search.documents import SearchClient

        from common.azure_auth import search_credential

        s = get_settings()
        self.index = index
        self.endpoint = s.search_endpoint
        self.client = SearchClient(s.search_endpoint, index, search_credential())

    def ensure_index(self) -> None:
        from azure.search.documents.indexes import SearchIndexClient
        from azure.search.documents.indexes.models import (
            HnswAlgorithmConfiguration,
            SearchableField,
            SearchField,
            SearchFieldDataType,
            SearchIndex,
            SimpleField,
            VectorSearch,
            VectorSearchProfile,
        )

        from common.azure_auth import search_credential

        fields = [
            SimpleField(name="id", type=SearchFieldDataType.String, key=True),
            SearchableField(name="content", type=SearchFieldDataType.String),
            SearchField(name="content_vector", type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
                        searchable=True, vector_search_dimensions=embedding_dim(),
                        vector_search_profile_name="hnsw-profile"),
            SearchableField(name="title", type=SearchFieldDataType.String),
            SimpleField(name="source", type=SearchFieldDataType.String, filterable=True),
            SimpleField(name="url", type=SearchFieldDataType.String),
            SimpleField(name="topic", type=SearchFieldDataType.String, filterable=True, facetable=True),
            SimpleField(name="language", type=SearchFieldDataType.String, filterable=True),
            SimpleField(name="cwe_id", type=SearchFieldDataType.String, filterable=True),
            SimpleField(name="owasp_id", type=SearchFieldDataType.String, filterable=True),
            SimpleField(name="rule_id", type=SearchFieldDataType.String, filterable=True),
            SimpleField(name="mandatory", type=SearchFieldDataType.Boolean, filterable=True),
            SimpleField(name="repo", type=SearchFieldDataType.String, filterable=True),
            SimpleField(name="fingerprint", type=SearchFieldDataType.String, filterable=True),
            SimpleField(name="concept", type=SearchFieldDataType.String, filterable=True),
        ]
        vs = VectorSearch(algorithms=[HnswAlgorithmConfiguration(name="hnsw")],
                          profiles=[VectorSearchProfile(name="hnsw-profile", algorithm_configuration_name="hnsw")])
        SearchIndexClient(self.endpoint, search_credential()).create_or_update_index(
            SearchIndex(name=self.index, fields=fields, vector_search=vs))

    def reset(self) -> None:
        from azure.search.documents.indexes import SearchIndexClient

        from common.azure_auth import search_credential

        try:
            SearchIndexClient(self.endpoint, search_credential()).delete_index(self.index)
        except Exception:
            pass
        self.ensure_index()

    def upsert(self, docs: list[dict]) -> None:
        if not docs:
            return
        vecs = get_embeddings().embed_documents([d["content"] for d in docs])
        batch = []
        for d, v in zip(docs, vecs, strict=False):
            row = {k: d.get(k) for k in FIELDS}
            row["mandatory"] = bool(d.get("mandatory")) if d.get("mandatory") not in (None, "") else None
            batch.append({"id": d["id"], "content": d["content"], "content_vector": v, **row})
        for i in range(0, len(batch), 100):
            self.client.merge_or_upload_documents(batch[i:i + 100])

    def count(self) -> int:
        return self.client.get_document_count()

    def hybrid_search(self, query: str, k: int = 5, filters: dict | None = None) -> list[dict]:
        from azure.search.documents.models import VectorizedQuery

        clauses = []
        for key, v in (filters or {}).items():
            if v is None:
                continue
            values = v if isinstance(v, (list, tuple, set)) else [v]
            clauses.append("(" + " or ".join(f"{key} eq '{str(x).replace(chr(39), chr(39) * 2)}'" for x in values) + ")")
        vq = VectorizedQuery(vector=get_embeddings().embed_query(query), k_nearest_neighbors=max(k, 10),
                             fields="content_vector")
        results = self.client.search(search_text=query, vector_queries=[vq], filter=" and ".join(clauses) or None,
                                     top=k, select=["id", "content", *FIELDS])
        return [{**{f: r.get(f) for f in ("id", "content", *FIELDS)}, "score": r.get("@search.score")} for r in results]


def get_store(index: str | None = None) -> ChromaStore | AzureSearchStore:
    with _CREATE_LOCK:  # threads (asyncio.to_thread) must not build two clients for the same store
        return _get_store(index)


get_store.cache_clear = lambda: _get_store.cache_clear()  # type: ignore[attr-defined]


@lru_cache(maxsize=4)
def _get_store(index: str | None = None) -> ChromaStore | AzureSearchStore:
    s = get_settings()
    name = index or s.search_index
    if s.use_mocks or not s.search_endpoint:
        return ChromaStore(name)
    return AzureSearchStore(name)
