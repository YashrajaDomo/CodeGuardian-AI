"""Order lookup with bound parameters."""
import hashlib


def find_order(conn, order_id: int):
    cursor = conn.cursor()
    cursor.execute("SELECT id, total FROM orders WHERE id = ?", (order_id,))
    return cursor.fetchone()


def cache_key(payload: str) -> str:
    return hashlib.md5(payload.encode(), usedforsecurity=False).hexdigest()
