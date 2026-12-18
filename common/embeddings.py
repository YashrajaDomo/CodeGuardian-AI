"""Embedding factory: Azure OpenAI embeddings or deterministic local hashing embeddings."""
from __future__ import annotations

import hashlib
import math
import re
from functools import lru_cache

from langchain_core.embeddings import Embeddings

from common.config import get_settings

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "is", "for", "on", "with", "be", "by", "it", "as",
         "that", "this", "are", "how", "should", "what", "can", "do", "i", "from", "at", "use"}


class HashingEmbeddings(Embeddings):
    """Feature-hashing embeddings over unigrams, bigrams and char trigrams (offline, deterministic)."""

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        toks = [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOP]
        feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
        for t in toks:
            feats += [t[i:i + 4] for i in range(max(1, len(t) - 3))]
        v = [0.0] * self.dim
        for f in feats:
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


@lru_cache(maxsize=1)
def get_embeddings() -> Embeddings:
    s = get_settings()
    if s.use_mocks:
        return HashingEmbeddings()
    from langchain_openai import AzureOpenAIEmbeddings

    from common.azure_auth import aoai_auth_kwargs

    return AzureOpenAIEmbeddings(azure_endpoint=s.aoai_endpoint, azure_deployment=s.embed_deployment,
                                 api_version=s.aoai_api_version, max_retries=6, **aoai_auth_kwargs())


def embedding_dim() -> int:
    emb = get_embeddings()
    return emb.dim if isinstance(emb, HashingEmbeddings) else len(emb.embed_query("dimension probe"))
