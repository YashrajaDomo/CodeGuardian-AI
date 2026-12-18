"""Evidence matching and fingerprints: the guard against hallucinated locations."""
from __future__ import annotations

import hashlib
import re

MASK_RE = re.compile(r"\*{4,}")


def normalise(code: str) -> str:
    return re.sub(r"\s+", " ", code).strip()


def _strip_line_numbers(text: str) -> str:
    return "\n".join(re.sub(r"^\s*\d+:\s?", "", ln) for ln in text.splitlines())


def evidence_pattern(evidence: str) -> re.Pattern[str]:
    """Build a whitespace-insensitive regex; masked secrets (****) match any characters."""
    norm = normalise(_strip_line_numbers(evidence))
    parts = MASK_RE.split(norm)
    body = ".+?".join(re.escape(p).replace(r"\ ", r"\s*") for p in parts)
    return re.compile(body, re.DOTALL)


def evidence_matches(evidence: str, lines: list[str], start: int, end: int, tolerance: int = 2) -> bool:
    """True if `evidence` occurs within lines[start-tolerance .. end+tolerance] (1-based, inclusive)."""
    if not evidence or not evidence.strip() or start < 1 or end < start or start > len(lines):
        return False
    lo = max(0, start - 1 - tolerance)
    hi = min(len(lines), end + tolerance)
    window = normalise("\n".join(lines[lo:hi]))
    pat = evidence_pattern(evidence)
    if pat.search(window):
        return True
    # multi-line evidence: accept if every non-empty evidence line occurs in the window
    ev_lines = [normalise(x) for x in _strip_line_numbers(evidence).splitlines() if x.strip()]
    return len(ev_lines) > 1 and all(evidence_pattern(x).search(window) for x in ev_lines)


SECRET_ASSIGN = re.compile(
    r"""(?i)\b\w*(?:pass(?:word|wd)?|secret|token|api[_-]?key|private[_-]?key|credential)\w*\s*[:=]\s*(['"])([^'"\s]{4,})\1""")
TEXT_FIELDS = ("title", "evidence", "explanation", "suggested_fix", "fix_example", "validation_note")


def secret_values(text: str | None) -> set[str]:
    """Literal values assigned to secret-like names that are not masked yet (no '*')."""
    return {m.group(2) for m in SECRET_ASSIGN.finditer(text or "") if "*" not in m.group(2)}


def redact_text_fields(finding: dict, values: set[str]) -> dict:
    """Mask every known secret value in all free-text fields (LLM explanations can quote the secret)."""
    for k in TEXT_FIELDS:
        v = finding.get(k)
        if isinstance(v, str):
            for s in sorted(values, key=len, reverse=True):
                v = mask_secret(v, s)
            finding[k] = v
    return finding


def unmasked_secret_fields(finding: dict) -> list[str]:
    return [k for k in TEXT_FIELDS if secret_values(finding.get(k) if isinstance(finding.get(k), str) else None)]


def mask_secret(text: str, secret: str) -> str:
    if not secret or len(secret) < 4:
        return text
    keep = secret[:2]
    return text.replace(secret, keep + "*" * max(4, len(secret) - 2))


def fingerprint(concept_or_rule: str, file_path: str, evidence: str) -> str:
    """Stable fingerprint: concept/rule id + path + normalised snippet hash (section Phase 7)."""
    snippet_hash = hashlib.sha256(normalise(evidence).encode()).hexdigest()
    raw = f"{concept_or_rule}|{file_path.replace(chr(92), '/')}|{snippet_hash}"
    return hashlib.sha256(raw.encode()).hexdigest()[:20]
