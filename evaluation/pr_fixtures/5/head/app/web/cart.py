"""Shopping cart persistence."""
import base64
import pickle


def load_cart(cookie_value: str) -> dict:
    return pickle.loads(base64.b64decode(cookie_value))
