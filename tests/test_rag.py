from rag.eval_retrieval import QUERIES, run
from rag.ingest import build_chunks, chunk
from rag.retrieve import retrieve, security_knowledge_search


def test_chunks_have_metadata_and_overlap():
    docs = build_chunks()
    assert len(docs) > 40
    assert all(d["source"] and d["content"] for d in docs)
    assert any(d["cwe_id"] == "CWE-89" and d["language"] == "python" for d in docs)
    assert any(d["rule_id"] == "ORG-SEC-001" and d["mandatory"] is True for d in docs)
    long = ("Sentence number %d is here. " * 400) % tuple(range(400))
    parts = chunk(long)
    assert len(parts) > 1 and parts[0][-60:].split(".")[-2] in parts[1]  # overlap carries text forward


def test_retrieval_checkpoint_at_least_9_of_10(tmp_path):
    hits, rows = run(out=tmp_path / "r.csv")
    assert len(rows) == len(QUERIES) == 10
    assert hits >= 9
    assert (tmp_path / "r.csv").exists()


def test_retrieve_filters_and_tool():
    out = retrieve("parameterised queries", language="python", cwe_id="CWE-89")
    assert out and all(p.cwe_id == "CWE-89" for p in out) and all(p.source for p in out)
    assert "javascript" not in " ".join(p.source.lower() for p in retrieve("child process exec", language="python"))
    js = security_knowledge_search.invoke({"query": "SQL injection", "language": "python"})
    assert "CWE-89" in js


def test_chroma_collection_is_per_embedding_model(monkeypatch):
    """Azure embeddings with local Chroma must not reuse the hashing-vector collection (dimension mismatch)."""
    from langchain_core.embeddings import Embeddings

    from common.embeddings import HashingEmbeddings
    from rag import store

    class Fake1536(Embeddings):
        def embed_documents(self, texts):
            return [[1.0] + [0.0] * 1535 for _ in texts]

        def embed_query(self, text):
            return [1.0] + [0.0] * 1535

    monkeypatch.setattr(store, "get_embeddings", lambda: HashingEmbeddings())
    assert store.ChromaStore("kb-test").col.name == "kb-test"
    monkeypatch.setattr(store, "get_embeddings", lambda: Fake1536())
    azure = store.ChromaStore("kb-test")
    assert azure.col.name == "kb-test-embed"
    azure.upsert([{"id": "d1", "content": "sql injection"}])  # would raise on a hashing-dim collection
    assert azure.count() == 1
    azure.reset()
