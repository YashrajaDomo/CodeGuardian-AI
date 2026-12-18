"""Helpers to turn raw analyser output into Finding objects (no LLM involved)."""
from __future__ import annotations

import hashlib
from pathlib import Path

from common.models import Category, Finding, Severity
from common.severity import concept_defaults, map_severity, owasp_for

GENERIC_FIX = {
    "sql-injection": ("Use parameterised queries; never build SQL with string formatting.",
                      'cursor.execute("SELECT * FROM users WHERE name = ?", (name,))'),
    "command-injection": ("Pass an argument list to subprocess without shell=True and validate inputs "
                          "against an allow-list.", 'subprocess.run(["convert", src, dst], check=True)'),
    "code-injection": ("Remove eval/exec on dynamic input; use ast.literal_eval or explicit parsing.",
                       "value = ast.literal_eval(text)"),
    "insecure-deserialization": ("Do not unpickle untrusted data; use JSON or a schema-validated format "
                                 "(yaml.safe_load for YAML).", "data = json.loads(payload)"),
    "hardcoded-secret": ("Remove the secret from source, rotate it, and load it from Key Vault or an "
                         "environment variable.", 'DB_PASSWORD = os.environ["DB_PASSWORD"]'),
    "weak-hash": ("Use SHA-256+ for integrity and a slow KDF (bcrypt/scrypt/argon2/PBKDF2) for passwords.",
                  'hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 600_000)'),
    "weak-random": ("Use the secrets module for security-sensitive randomness.", "token = secrets.token_urlsafe(32)"),
    "tls-verify-disabled": ("Keep certificate verification enabled (verify=True or a CA bundle path).",
                            "requests.get(url, timeout=10)"),
    "debug-enabled": ("Disable debug mode in production; drive it from configuration.", "app.run(debug=False)"),
    "insecure-tempfile": ("Use tempfile.mkstemp/NamedTemporaryFile instead of mktemp.",
                          "fd, path = tempfile.mkstemp()"),
    "vulnerable-dependency": ("Upgrade the package to a fixed version and re-run the dependency audit.", None),
    "xxe": ("Use defusedxml to parse untrusted XML.", "from defusedxml.ElementTree import fromstring"),
    "off-by-one": ("Iterate over range(len(x)) or directly over the sequence.", "for item in items: ..."),
    "null-dereference": ("Check for None before dereferencing the result.",
                         "m = re.match(p, s)\nif m is None:\n    raise ValueError('bad input')"),
    "resource-leak": ("Use a context manager so the resource is always released.",
                      "with open(path) as fh:\n    data = fh.read()"),
    "mutable-default": ("Use None as default and create the container inside the function.",
                        "def f(items=None):\n    items = [] if items is None else items"),
    "literal-identity": ("Compare values with == / != instead of is.", "if status == 'ok': ..."),
    "swallowed-exception": ("Catch specific exceptions and log or re-raise them; never silently pass.",
                            "except ValueError as exc:\n    log.warning('bad value', exc_info=exc)"),
    "bare-except": ("Catch specific exception types.", "except (KeyError, ValueError):"),
    "syntax-error": ("Fix the syntax error so the module can be imported.", None),
    "undefined-name": ("Define or import the name before use.", None),
    "unused-import": ("Remove the unused import.", None),
    "unused-variable": ("Remove the variable or use it.", None),
    "star-import": ("Import names explicitly.", "from os.path import join, exists"),
    "long-function": ("Split the function into smaller, single-purpose functions.", None),
    "too-many-params": ("Group related parameters into a dataclass or config object.", None),
    "complexity": ("Reduce branching: extract helpers, use lookup tables or early returns.", None),
    "deep-nesting": ("Flatten nesting with guard clauses and helper functions.", None),
    "global-statement": ("Avoid mutable globals; pass state explicitly or use a class.", None),
    "dead-code": ("Remove unreachable code after return/raise.", None),
    "naming": ("Follow PEP 8 naming: snake_case functions, CapWords classes.", None),
    "duplicate-code": ("Extract the duplicated logic into a shared helper.", None),
}


def read_lines(base: Path, rel: str) -> list[str]:
    p = (base / rel)
    try:
        return p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return []


def snippet(lines: list[str], start: int, end: int, max_lines: int = 4) -> str:
    if not lines or start < 1:
        return ""
    end = max(start, min(end, start + max_lines - 1, len(lines)))
    return "\n".join(lines[start - 1:end]).strip("\n")


def make_finding(tool: str, rule_id: str, concept: str, title: str, file_path: str, start: int, end: int,
                 evidence: str, explanation: str, level: str | None = None, cwe: str | None = None,
                 category: Category | None = None, severity: Severity | None = None,
                 fix: str | None = None, fix_example: str | None = None, extra: dict | None = None) -> Finding:
    d_cat, d_sev, d_cwe = concept_defaults(concept)
    cat = category or d_cat
    cwe = cwe or d_cwe
    sev = severity or (d_sev if level is None else max(d_sev, map_severity(cat, cwe, level),
                                                        key=lambda s: -list(Severity).index(s)))
    g_fix, g_example = GENERIC_FIX.get(concept, ("Review and fix the issue.", None))
    file_path = file_path.replace("\\", "/").removeprefix("./")
    fid = hashlib.sha1(f"{tool}|{rule_id}|{file_path}|{start}".encode()).hexdigest()[:10]
    return Finding(id=f"{tool}-{fid}", category=cat, severity=sev, title=title, file_path=file_path,
                   start_line=start, end_line=max(start, end), evidence=evidence, explanation=explanation,
                   rule_id=rule_id, cwe=cwe, owasp=owasp_for(cwe), suggested_fix=fix or g_fix,
                   fix_example=fix_example if fix_example is not None else g_example, tools=[tool], concept=concept,
                   extra=extra or {})
