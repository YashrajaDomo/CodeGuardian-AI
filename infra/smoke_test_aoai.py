"""Phase 1 checkpoint: call the chat and embedding deployments through the application's own code path
(Key Vault-held key or Entra ID token; nothing stored locally) and touch every Azure data service.

Usage: python infra/smoke_test_aoai.py      (reads infra/.env.azure written by infra/setup.sh)
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load_azure_env() -> None:
    p = ROOT / "infra" / ".env.azure"
    if not p.exists():
        raise SystemExit("infra/.env.azure missing; run infra/setup.sh first")
    for line in p.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip()
    os.environ["USE_MOCKS"] = "false"
    os.environ["GITHUB_MOCK"] = "true"
    os.environ.pop("AZURE_CLIENT_ID", None)  # locally authenticate as the signed-in user (az login)


def main() -> int:
    load_azure_env()
    from common.config import get_settings

    s = get_settings()
    ok = True

    def check(name: str, fn) -> None:  # noqa: ANN001
        nonlocal ok
        t = time.time()
        try:
            print(f"[PASS] {name}: {fn()} ({time.time() - t:.1f}s)")
        except Exception as exc:
            ok = False
            print(f"[FAIL] {name}: {type(exc).__name__}: {str(exc)[:300]}")

    from common.embeddings import get_embeddings
    from common.llm import get_chat_model

    check("chat deployment", lambda: get_chat_model().invoke("Reply with exactly: CodeGuardian ready").content)
    check("embedding deployment", lambda: f"{len(get_embeddings().embed_query('parameterised SQL query'))} dims")

    def search() -> str:
        from azure.search.documents.indexes import SearchIndexClient

        from common.azure_auth import search_credential

        return f"indexes={list(SearchIndexClient(s.search_endpoint, search_credential()).list_index_names())}"

    def cosmos() -> str:
        from common.memory import get_memory

        m = get_memory()
        m.b.upsert("runs", {"id": "smoke-test", "repo": "smoke", "status": "smoke"})
        return f"read back: {m.b.get('runs', 'smoke-test', 'smoke')['status']}"

    def blob() -> str:
        from common.storage import get_storage

        st = get_storage()
        st.save("smoke/hello.json", b'{"ok": true}', "application/json")
        return f"read back: {st.get('smoke/hello.json').decode()}"

    check("AI Search", search)
    check("Cosmos DB", cosmos)
    check("Blob Storage", blob)
    print("ALL PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
