import pytest
from pydantic import ValidationError

from common.evidence import evidence_matches, fingerprint, mask_secret
from common.models import Category, Finding, Severity
from common.severity import is_blocking, map_severity, owasp_for

SAMPLE = {
    "id": "CG-0007", "category": "vulnerability", "severity": "critical",
    "title": "SQL injection through string-formatted query", "file_path": "app/db/users.py",
    "start_line": 42, "end_line": 47, "evidence": "query = \"SELECT * FROM users WHERE name = '%s'\" % name",
    "explanation": "User-controlled input is concatenated into the SQL statement.", "rule_id": "B608",
    "cwe": "CWE-89", "owasp": "A03:2021 Injection",
    "suggested_fix": 'cursor.execute("SELECT * FROM users WHERE name = %s", (name,))', "confidence": 0.94,
    "validated": True,
}


def test_finding_validates_sample_json():
    f = Finding.model_validate(SAMPLE)
    assert f.category == Category.VULNERABILITY and f.severity == Severity.CRITICAL
    assert Finding.model_validate_json(f.model_dump_json()) == f


def test_finding_rejects_bad_enum():
    with pytest.raises(ValidationError):
        Finding.model_validate({**SAMPLE, "severity": "catastrophic"})


def test_severity_mapping_and_gate_effect():
    assert map_severity(Category.VULNERABILITY, "CWE-89", "medium") == Severity.CRITICAL
    assert map_severity(Category.VULNERABILITY, "CWE-327", "low") == Severity.MAJOR
    assert map_severity(Category.CODE_SMELL, None, "high") == Severity.INFO
    assert map_severity(Category.BUG, None, "low") == Severity.MINOR
    assert is_blocking(Category.VULNERABILITY, Severity.MAJOR)
    assert is_blocking(Category.BUG, Severity.CRITICAL)
    assert not is_blocking(Category.BUG, Severity.MINOR)
    assert not is_blocking(Category.CODE_SMELL, Severity.INFO)
    assert owasp_for("CWE-89") == "A03:2021 Injection"


def test_evidence_matching_and_masking():
    lines = ["def f(name):", "    q = f\"SELECT * FROM t WHERE n = '{name}'\"", "    cur.execute(q)"]
    assert evidence_matches("cur.execute(q)", lines, 3, 3)
    assert evidence_matches("q = f\"SELECT *   FROM t WHERE n = '{name}'\"", lines, 2, 2)  # whitespace-insensitive
    assert not evidence_matches("cur.execute(other)", lines, 3, 3)
    assert not evidence_matches("cur.execute(q)", lines, 50, 50)
    secret_line = ['PASSWORD = "Sup3rS3cretValue"']
    masked = mask_secret(secret_line[0], "Sup3rS3cretValue")
    assert "Sup3rS3cretValue" not in masked and evidence_matches(masked, secret_line, 1, 1)


def test_fingerprint_is_stable_and_whitespace_insensitive():
    a = fingerprint("sql-injection", "app/x.py", "cur.execute( q )")
    b = fingerprint("sql-injection", "app\\x.py", "cur.execute(  q  )")
    assert a == b and len(a) == 20
    assert a != fingerprint("sql-injection", "app/y.py", "cur.execute( q )")
