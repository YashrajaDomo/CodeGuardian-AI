"""Azure authentication: Entra ID (managed identity in Azure, `az login` locally) by default.

When RBAC roles cannot be granted (Contributor-only subscriptions), service keys are stored in Key Vault and
fetched at runtime with the managed identity; nothing is ever stored in code or images.
"""
from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=1)
def credential():
    from azure.identity import DefaultAzureCredential

    from common.config import get_settings

    client_id = get_settings().azure_client_id or None
    return DefaultAzureCredential(managed_identity_client_id=client_id, exclude_interactive_browser_credential=True)


def aoai_token_provider():
    from azure.identity import get_bearer_token_provider

    return get_bearer_token_provider(credential(), "https://cognitiveservices.azure.com/.default")


def aoai_auth_kwargs() -> dict:
    """kwargs for AzureChatOpenAI / AzureOpenAIEmbeddings: API key from Key Vault, else Entra token."""
    from common.config import get_settings

    key = get_settings().secret("AOAI_API_KEY")
    return {"api_key": key} if key else {"azure_ad_token_provider": aoai_token_provider()}


def search_credential():
    from azure.core.credentials import AzureKeyCredential

    from common.config import get_settings

    key = get_settings().secret("SEARCH_API_KEY")
    return AzureKeyCredential(key) if key else credential()


def cosmos_credential():
    from common.config import get_settings

    return get_settings().secret("COSMOS_KEY") or credential()
