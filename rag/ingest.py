"""Ingest the knowledge base: heading-aware chunking with overlap, metadata, embeddings, batch upload.

Run: python -m rag.ingest [--reset]
"""
from __future__ import annotations

import argparse
import hashlib
import re
import threading
from pathlib import Path

from rag.store import AzureSearchStore, get_store

DATA_DIR = Path(__file__).resolve().parent / "data"
CHUNK_TOKENS = 650  # within the 500-800 token guidance
OVERLAP = 0.12  # 10-15 percent overlap
CHARS_PER_TOKEN = 4


def parse_doc(path: Path) -> tuple[dict, list[tuple[str, dict, str]]]:
    text = path.read_text(encoding="utf-8")
    front: dict = {}
    m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                front[k.strip()] = v.strip()
        text = text[m.end():]
    sections = []
    for block in re.split(r"(?m)^## ", text)[1:]:
        heading, _, body = block.partition("\n")
        meta: dict = {}
        mm = re.match(r"^Meta:\s*(.+)$", body.strip().splitlines()[0]) if body.strip() else None
        if mm:
            for pair in mm.group(1).split(";"):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    meta[k.strip()] = v.strip()
            body = body.strip().split("\n", 1)[1] if "\n" in body.strip() else ""
        sections.append((heading.strip(), meta, " ".join(body.split())))
    return front, sections


def chunk(text: str) -> list[str]:
    size = CHUNK_TOKENS * CHARS_PER_TOKEN
    if len(text) <= size:
        return [text]
    step = int(size * (1 - OVERLAP))
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):  # break on a sentence boundary when possible
            cut = text.rfind(". ", start + step // 2, end)
            end = cut + 1 if cut > 0 else end
        out.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - int(size * OVERLAP), start + 1)
    return out


def build_chunks(data_dir: Path = DATA_DIR) -> list[dict]:
    docs = []
    for path in sorted(data_dir.glob("*.md")):
        front, sections = parse_doc(path)
        for heading, meta, body in sections:
            for i, part in enumerate(chunk(body)):
                cid = hashlib.sha1(f"{path.name}|{heading}|{i}".encode()).hexdigest()[:24]
                mandatory = meta.get("mandatory")
                docs.append({
                    "id": cid,
                    "content": f"{heading}. {part}",
                    "title": heading,
                    "source": front.get("source", path.stem),
                    "url": front.get("url", ""),
                    "topic": front.get("topic", ""),
                    "language": front.get("language", "any"),
                    "cwe_id": meta.get("cwe_id", ""),
                    "owasp_id": meta.get("owasp_id", ""),
                    "rule_id": meta.get("rule_id", ""),
                    "mandatory": (mandatory == "true") if mandatory else "",
                    "repo": "",  # empty = knowledge base (memory documents carry their repository key)
                })
    return docs


def ingest(reset: bool = False) -> int:
    store = get_store()
    if reset:
        store.reset()
    elif isinstance(store, AzureSearchStore):
        store.ensure_index()
    docs = build_chunks()
    store.upsert(docs)
    return len(docs)


_INGEST_LOCK = threading.Lock()


def ensure_ingested() -> None:
    """Idempotent: populate the knowledge index if it is empty (serialised across threads)."""
    with _INGEST_LOCK:
        _ensure_ingested()


def _ensure_ingested() -> None:
    store = get_store()
    try:
        if store.count() > 0:
            return
    except Exception:
        pass
    ingest(reset=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--azure", action="store_true", help="use infra/.env.azure (Azure AI Search)")
    args = ap.parse_args()
    if args.azure:
        from infra.smoke_test_aoai import load_azure_env

        load_azure_env()
    n = ingest(args.reset)
    print(f"ingested {n} chunks")
