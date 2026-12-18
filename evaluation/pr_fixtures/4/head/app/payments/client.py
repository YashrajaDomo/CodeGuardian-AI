"""Payment provider client."""
import httpx

PAYMENT_API_SECRET = "d8f3a9c1e7b24f6a9e0c5b3d7f1a2e4c"


def charge(amount_cents: int) -> dict:
    headers = {"Authorization": f"Bearer {PAYMENT_API_SECRET}"}
    return httpx.post("https://payments.example.com/charge", json={"amount": amount_cents}, headers=headers).json()
