"""Configuration loader (Appendix B keys + local fallbacks). Secrets resolve from env, then Key Vault."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    use_mocks: bool = True
    log_level: str = "INFO"
    api_key: str = ""

    aoai_endpoint: str = ""
    aoai_api_version: str = "2025-04-01-preview"
    chat_deployment: str = "chat"
    chat_model: str = "gpt-5-nano"  # underlying model of the chat deployment (reasoning models reject temperature)
    reasoning_effort: str = "low"  # minimal | low | medium | high (gpt-5 / o-series only)
    embed_deployment: str = "embed"
    azure_client_id: str = ""

    search_endpoint: str = ""
    search_index: str = "security-knowledge"
    search_memory_index: str = "findings-memory"

    cosmos_endpoint: str = ""
    cosmos_db: str = "codeguardian"
    blob_account_url: str = ""
    report_container: str = "reports"

    keyvault_url: str = ""
    applicationinsights_connection_string: str = ""
    slack_webhook_url: str = ""
    jaeger_ui_url: str = ""
    # Key-based fallbacks (used only when RBAC cannot be granted). Leave empty: they are read from Key Vault
    # secrets aoai-api-key, search-api-key, blob-connection-string, cosmos-key. Empty everywhere = Entra ID.
    aoai_api_key: str = ""
    search_api_key: str = ""
    blob_connection_string: str = ""
    cosmos_key: str = ""
    webhook_secret: str = ""
    github_app_id: str = ""
    github_private_key: str = ""
    github_read_token: str = ""
    github_write_token: str = ""
    github_mock: bool = True
    github_api_url: str = "https://api.github.com"
    allowed_git_hosts: str = "github.com"

    repo_mcp_url: str = ""
    analysis_mcp_url: str = ""
    github_mcp_url: str = ""
    report_mcp_url: str = ""

    scanner_a2a_url: str = ""
    validator_a2a_url: str = ""
    report_a2a_url: str = ""
    report_validator_a2a_url: str = ""
    prgate_a2a_url: str = ""
    a2a_timeout_seconds: int = 300  # per A2A task; one retry, then the workflow fails closed
    public_base_url: str = "http://localhost:8080"  # orchestrator URL used in PR comments / report links
    ui_base_url: str = "http://localhost:5173"
    scan_parallel_groups: int = 4  # LangGraph fan-out: max file groups scanned in parallel
    pr_reviewers: str = ""  # comma-separated users allowed to override a blocked PR (empty = any API-key holder)

    foundry_project_endpoint: str = ""
    foundry_agent_id: str = ""

    local_llm_base_url: str = ""
    local_llm_model: str = "qwen2.5-coder:7b"
    data_dir: Path = ROOT_DIR / "data"
    work_dir: Path = ROOT_DIR / ".work"
    local_repos_root: Path = ROOT_DIR / "evaluation"

    max_files: int = 200
    max_file_kb: int = 1000           # files above this size are skipped (cost + DoS control)
    max_tokens_per_scan: int = 400_000  # LLM token budget per scan across all agents; 0 = unlimited
    max_tokens_per_file: int = 6000
    max_llm_files: int = 8
    max_tool_calls: int = 400
    scan_timeout_seconds: int = 600
    tool_timeout_seconds: int = 180
    rag_top_k: int = 5
    use_rag: bool = True
    prompt_version: str = "v2"

    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8000
    internal_token: str = ""  # shared bearer for internal MCP/A2A calls (Entra ID tokens in Azure, Phase 9)

    @property
    def sqlite_path(self) -> Path:
        return self.data_dir / "memory.sqlite"

    @property
    def checkpoint_path(self) -> Path:
        return self.data_dir / "checkpoints.sqlite"

    @property
    def chroma_dir(self) -> Path:
        return self.data_dir / "chroma"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    def secret(self, name: str) -> str:
        """Return a secret: env/settings first, then Key Vault (Azure mode). Names use env style."""
        value = getattr(self, name.lower(), "") or os.environ.get(name.upper(), "")
        if value or self.use_mocks or not self.keyvault_url:
            return value
        return _keyvault_secret(self.keyvault_url, name.lower().replace("_", "-"), self.azure_client_id)


@lru_cache(maxsize=64)
def _keyvault_secret(vault_url: str, secret_name: str, client_id: str) -> str:
    from azure.keyvault.secrets import SecretClient

    from common.azure_auth import credential

    try:
        return SecretClient(vault_url=vault_url, credential=credential()).get_secret(secret_name).value or ""
    except Exception:  # missing secret -> empty; callers fail closed
        return ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    s = Settings()
    for p in (s.data_dir, s.work_dir):
        Path(p).mkdir(parents=True, exist_ok=True)
    return s


def reset_settings() -> None:
    get_settings.cache_clear()
