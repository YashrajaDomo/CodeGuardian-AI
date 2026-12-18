"""retrieve(query, language, k): hybrid search returning passages with source citations,
plus the LangChain tool `security_knowledge_search` used by the agents."""
from __future__ import annotations

import json

from langchain_core.tools import tool
from pydantic import BaseModel

from common.config import get_settings
from rag.store import get_store


class Passage(BaseModel):
    content: str
    source: str
    title: str = ""
    url: str = ""
    cwe_id: str = ""
    owasp_id: str = ""
    rule_id: str = ""
    score: float = 0.0


def retrieve(query: str, language: str | None = None, k: int | None = None, cwe_id: str | None = None,
             topic: str | None = None) -> list[Passage]:
    k = k or get_settings().rag_top_k
    filters: dict = {}
    if language:
        filters["language"] = [language, "any"]
    if cwe_id:
        filters["cwe_id"] = cwe_id
    if topic:
        filters["topic"] = topic
    s = get_settings()
    if s.search_index == s.search_memory_index:  # shared index (e.g. Free tier quota): exclude memory documents
        filters["repo"] = ""
    hits = get_store().hybrid_search(query, k=k, filters=filters)
    if not hits and cwe_id:  # relax the CWE filter rather than return nothing
        filters.pop("cwe_id")
        hits = get_store().hybrid_search(query, k=k, filters=filters)
    return [Passage(content=h.get("content", ""), source=h.get("source") or "", title=h.get("title") or "",
                    url=h.get("url") or "", cwe_id=h.get("cwe_id") or "", owasp_id=h.get("owasp_id") or "",
                    rule_id=h.get("rule_id") or "", score=float(h.get("score") or 0)) for h in hits]


@tool("security_knowledge_search")
def security_knowledge_search(query: str, language: str = "python", cwe_id: str = "") -> str:
    """Search the secure-coding knowledge base (OWASP Top 10, CWE, language guides, organisation standards,
    remediation patterns). Returns passages with source citations as JSON."""
    passages = retrieve(query, language=language or None, cwe_id=cwe_id or None)
    return json.dumps([p.model_dump() for p in passages])
