import pytest

from mcp_servers.repo_mcp import tools


def test_path_traversal_rejected(seeded_repo_id):
    with pytest.raises(ValueError):
        tools.read_file(seeded_repo_id, "../../etc/passwd")
    with pytest.raises(ValueError):
        tools._safe("../outside")
    with pytest.raises(ValueError):
        tools.list_files("../" + seeded_repo_id)
    assert tools.get_file_hash(seeded_repo_id, "../../secret.txt")["exists"] is False


def test_clone_rejects_unsafe_sources():
    with pytest.raises(ValueError):
        tools.clone_repo("local:../../")
    with pytest.raises(ValueError):
        tools.clone_repo("file:///etc")
    with pytest.raises(ValueError):
        tools.clone_repo("https://evil.example.com/x/y.git")
    with pytest.raises(ValueError):
        tools.clone_repo("https://github.com/a/b", ref="main; rm -rf /")


def test_list_read_search_hash(seeded_repo_id):
    files = tools.list_files(seeded_repo_id)["files"]
    assert "app/db/users.py" in files and all(f.endswith(".py") for f in files)
    r = tools.read_file(seeded_repo_id, "app/db/users.py", 13, 14)
    assert r["content"].startswith("13: ") and "cursor.execute(query)" in r["lines"][1]
    m = tools.search_code(seeded_repo_id, "pickle.loads")["matches"]
    assert m and m[0]["file"] == "app/utils/serialization.py"
    h = tools.get_file_hash(seeded_repo_id, "app/db/users.py")
    assert h["exists"] and h["lines"] == 33 and len(h["sha256"]) == 64
