"""Report storage: Azure Blob Storage or a local folder (USE_MOCKS=true)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from common.config import get_settings


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str) -> Path:
        p = (self.root / name).resolve()
        if self.root not in p.parents:
            raise ValueError("invalid report name")
        return p

    def save(self, name: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        p = self._path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return f"/reports/{name}"

    def get(self, name: str) -> bytes | None:
        p = self._path(name)
        return p.read_bytes() if p.exists() else None

    def list(self, prefix: str = "") -> list[str]:
        return sorted(str(p.relative_to(self.root)).replace("\\", "/") for p in self.root.rglob("*")
                      if p.is_file() and str(p.relative_to(self.root)).replace("\\", "/").startswith(prefix))


class BlobStorage:
    def __init__(self, account_url: str, container: str) -> None:
        from azure.storage.blob import BlobServiceClient

        from common.azure_auth import credential

        conn = get_settings().secret("BLOB_CONNECTION_STRING")
        self.client = BlobServiceClient.from_connection_string(conn) if conn else \
            BlobServiceClient(account_url=account_url, credential=credential())
        self.container = self.client.get_container_client(container)
        if not self.container.exists():
            self.container.create_container()

    def save(self, name: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        from azure.storage.blob import ContentSettings

        self.container.upload_blob(name, data, overwrite=True, content_settings=ContentSettings(content_type=content_type))
        return f"/reports/{name}"  # served through the orchestrator (no public blob access)

    def get(self, name: str) -> bytes | None:
        blob = self.container.get_blob_client(name)
        return blob.download_blob().readall() if blob.exists() else None

    def list(self, prefix: str = "") -> list[str]:
        return sorted(b.name for b in self.container.list_blobs(name_starts_with=prefix or None))


@lru_cache(maxsize=1)
def get_storage() -> LocalStorage | BlobStorage:
    s = get_settings()
    if s.use_mocks or not s.blob_account_url:
        return LocalStorage(s.reports_dir)
    return BlobStorage(s.blob_account_url, s.report_container)
