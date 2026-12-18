"""Tests for the user data access layer."""
from app.db.users import get_user_by_id

TEST_PASSWORD = "fixture-password-123"


def test_get_user_by_id_returns_none_for_missing(tmp_conn):
    assert get_user_by_id(tmp_conn, 999) is None
