"""Login tests (fixtures only)."""

TEST_PASSWORD = "fixture-password-123"


def test_password_fixture_length():
    assert len(TEST_PASSWORD) > 8
