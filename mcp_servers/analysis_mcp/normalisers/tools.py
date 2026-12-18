"""Normalisers: Bandit, Semgrep, Ruff, Gitleaks and pip-audit JSON -> Finding objects."""
from __future__ import annotations

import re
from pathlib import Path

from common.evidence import mask_secret
from common.models import Category, Finding, Severity
from mcp_servers.analysis_mcp.normalisers.base import make_finding, read_lines, snippet

# ----------------------------------------------------------------------------- Bandit
BANDIT_CONCEPTS = {
    "B102": "code-injection", "B307": "code-injection",
    "B301": "insecure-deserialization", "B302": "insecure-deserialization", "B506": "insecure-deserialization",
    "B303": "weak-hash", "B304": "weak-hash", "B305": "weak-hash", "B324": "weak-hash",
    "B311": "weak-random",
    "B105": "hardcoded-secret", "B106": "hardcoded-secret", "B107": "hardcoded-secret",
    "B501": "tls-verify-disabled", "B201": "debug-enabled", "B306": "insecure-tempfile",
    "B602": "command-injection", "B605": "command-injection", "B604": "command-injection", "B609": "command-injection",
    "B608": "sql-injection", "B610": "sql-injection", "B611": "sql-injection",
    "B110": "swallowed-exception", "B112": "swallowed-exception",
    "B313": "xxe", "B314": "xxe", "B318": "xxe", "B319": "xxe", "B320": "xxe", "B408": "xxe", "B405": "xxe",
}
BANDIT_SKIP = {"B101", "B403", "B404", "B603", "B607"}


def normalise_bandit(raw: dict, base: Path) -> list[Finding]:
    out = []
    for r in raw.get("results", []):
        tid = r.get("test_id", "")
        if tid in BANDIT_SKIP:
            continue
        concept = BANDIT_CONCEPTS.get(tid)
        cwe = f"CWE-{r['issue_cwe']['id']}" if r.get("issue_cwe", {}).get("id") else None
        if concept is None:
            concept = "swallowed-exception" if cwe == "CWE-703" else "code-injection" if cwe == "CWE-94" else None
        if concept is None:
            continue
        rel = str(Path(r["filename"]).resolve().relative_to(base.resolve())) if Path(r["filename"]).is_absolute() \
            else r["filename"]
        rel = rel.replace("\\", "/").removeprefix("./")
        lines = read_lines(base, rel)
        line = int(r["line_number"])
        rng = r.get("line_range") or [line]
        cat = Category.ERROR if concept == "swallowed-exception" else None
        title, text, ev = r.get("issue_text", tid), r.get("issue_text", ""), snippet(lines, line, max(rng))
        if concept == "hardcoded-secret":  # Bandit quotes the secret in its message: never propagate it
            m = re.search(r"'([^']{4,})'", text)
            if m:
                ev = mask_secret(ev, m.group(1))
            title = "Possible hard-coded credential"
            text = "A credential literal is assigned in source code (Bandit hard-coded password check)."
        out.append(make_finding("bandit", tid, concept, title, rel, line, max(rng), ev, text,
                                level=r.get("issue_severity"),
                                category=cat, extra={"confidence": r.get("issue_confidence"),
                                                     "more_info": r.get("more_info")}))
    return out


# ----------------------------------------------------------------------------- Semgrep
def normalise_semgrep(raw: dict, base: Path) -> list[Finding]:
    out = []
    for r in raw.get("results", []):
        extra = r.get("extra", {})
        meta = extra.get("metadata", {})
        concept = meta.get("concept") or "code-injection"
        cwe_meta = meta.get("cwe")
        cwe = None
        if cwe_meta:
            first = cwe_meta[0] if isinstance(cwe_meta, list) else cwe_meta
            m = re.match(r"(CWE-\d+)", str(first))
            cwe = m.group(1) if m else None
        rel = r["path"].replace("\\", "/").removeprefix("./")
        if Path(rel).is_absolute():
            rel = str(Path(rel).resolve().relative_to(base.resolve())).replace("\\", "/")
        lines = read_lines(base, rel)
        s, e = int(r["start"]["line"]), int(r["end"]["line"])
        level = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}.get(extra.get("severity", ""), "medium")
        rule = r["check_id"].split(".")[-1]
        out.append(make_finding("semgrep", rule, concept, extra.get("message", rule).split(".")[0], rel, s, e,
                                snippet(lines, s, e), extra.get("message", ""), level=level, cwe=cwe))
    return out


# ----------------------------------------------------------------------------- Ruff
RUFF_CONCEPTS = {
    "F401": "unused-import", "F841": "unused-variable", "F403": "star-import", "F632": "literal-identity",
    "F821": "undefined-name", "E722": "bare-except", "B006": "mutable-default", "SIM115": "resource-leak",
    "C901": "complexity", "PLR0911": "complexity", "PLR0912": "complexity", "PLR0913": "too-many-params",
    "PLR0915": "long-function", "PLW0603": "global-statement", "N801": "naming", "N802": "naming",
    "E999": "syntax-error",
}
RUFF_SELECT = ",".join(k for k in RUFF_CONCEPTS if k != "E999")


def normalise_ruff(raw: list, base: Path) -> list[Finding]:
    out = []
    for r in raw:
        code = r.get("code") or "E999"  # ruff reports syntax errors with code null
        concept = RUFF_CONCEPTS.get(code)
        if not concept:
            continue
        rel = r["filename"]
        if Path(rel).is_absolute():
            rel = str(Path(rel).resolve().relative_to(base.resolve()))
        rel = rel.replace("\\", "/").removeprefix("./")
        lines = read_lines(base, rel)
        s = int(r["location"]["row"])
        e = int(r.get("end_location", {}).get("row", s))
        if concept in ("long-function", "complexity", "too-many-params", "naming"):
            e = s  # report the definition line, not the whole body
        out.append(make_finding("ruff", code, concept, r.get("message", code), rel, s, e, snippet(lines, s, e, 2),
                                r.get("message", ""), extra={"url": r.get("url")}))
    return out


# ----------------------------------------------------------------------------- Gitleaks
def normalise_gitleaks(raw: list, base: Path) -> list[Finding]:
    out = []
    for r in raw or []:
        rel = r.get("File", "").replace("\\", "/").removeprefix("./")
        if Path(rel).is_absolute():
            rel = str(Path(rel).resolve().relative_to(base.resolve())).replace("\\", "/")
        lines = read_lines(base, rel)
        s, e = int(r.get("StartLine", 1)), int(r.get("EndLine", r.get("StartLine", 1)))
        ev = mask_secret(snippet(lines, s, e, 2), r.get("Secret", ""))
        out.append(make_finding("gitleaks", r.get("RuleID", "secret"), "hardcoded-secret",
                                f"Hard-coded secret ({r.get('Description') or r.get('RuleID')})", rel, s, e, ev,
                                "A credential is committed to source control; anyone with repository access "
                                "can use it.", level="high"))
    return out


# ----------------------------------------------------------------------------- pip-audit
def normalise_pip_audit(raw: dict | list, base: Path, req_file: str, source: str = "pip-audit") -> list[Finding]:
    deps = raw.get("dependencies", []) if isinstance(raw, dict) else raw
    lines = read_lines(base, req_file)
    out = []
    for d in deps:
        vulns = d.get("vulns") or []
        if not vulns:
            continue
        name, ver = d.get("name", ""), d.get("version", "")
        line = next((i for i, ln in enumerate(lines, 1)
                     if re.match(rf"^\s*{re.escape(name)}\s*([=<>!~]|$)", ln, re.IGNORECASE)), 1)
        ids = [v.get("id") for v in vulns if v.get("id")]
        aliases = sorted({a for v in vulns for a in v.get("aliases", []) if a.startswith("CVE-")})
        fixes = sorted({fv for v in vulns for fv in v.get("fix_versions", [])})
        refs = ", ".join(aliases or ids)
        fix = f"Upgrade {name} to {fixes[-1]} or later." if fixes else f"Replace or upgrade {name}; no fixed version listed."
        desc = (vulns[0].get("description") or "").strip().split("\n")[0][:300]
        out.append(make_finding(source, ids[0] if ids else "dependency", "vulnerable-dependency",
                                f"Vulnerable dependency {name} {ver} ({refs})", req_file, line, line,
                                snippet(lines, line, line, 1),
                                f"{name} {ver} has known vulnerabilities ({refs}). {desc}".strip(),
                                severity=Severity.MAJOR, fix=fix, fix_example=f"{name}>={fixes[-1]}" if fixes else None,
                                extra={"advisories": ids, "aliases": aliases, "fix_versions": fixes}))
    return out
