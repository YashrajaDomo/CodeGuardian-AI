"""Deterministic reachability/mitigation analysis that backs the Code Validation Agent's LLM judgement."""
from __future__ import annotations

import ast
import builtins
import re

from common.models import Finding

BUILTINS = set(dir(builtins))
TAINT_CALLS = ("input", "request.", "sys.argv", "os.environ", "os.getenv", "flask.request", "args.get", "form.get",
               "json.get", "headers.get", "cookies.get", "recv(", "read(")
SINK_ATTRS = {"execute", "executemany", "executescript", "raw", "system", "popen", "run", "call", "Popen",
              "check_output", "check_call", "eval", "exec"}
SECURITY_WORDS = ("token", "password", "passwd", "secret", "nonce", "salt", "otp", "session", "key", "csrf", "auth",
                  "crypt", "reset")
TEST_PATH_RE = re.compile(r"(^|/)(tests?|testing)/|(^|/)test_[^/]+\.py$|_test\.py$|(^|/)conftest\.py$")
SECURITY_RE = re.compile(r"\b(tokens?|passwords?|passwd|secrets?|nonce|salt|otp|session\w*|csrf|auth\w*|crypt\w*|reset|keys?|\w+_keys?)\b")
PLACEHOLDER_RE = re.compile(r"""['"](|x+|\*+|changeme|change-me|example|dummy|<[^>]*>|\$\{[^}]*\})['"]""", re.I)


def _enclosing_function(tree: ast.AST, line: int) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    best = None
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno <= line <= (n.end_lineno or n.lineno):
            if best is None or n.lineno >= best.lineno:
                best = n
    return best


def _module_constants(tree: ast.Module) -> set[str]:
    out = set()
    for st in tree.body:
        if isinstance(st, ast.Assign) and isinstance(st.value, (ast.Constant, ast.Tuple, ast.List, ast.Dict)):
            out |= {t.id for t in st.targets if isinstance(t, ast.Name)}
    return out


def _taint(source: str, f: Finding) -> tuple[bool | None, list[str]]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None, []
    fn = _enclosing_function(tree, f.start_line)
    if fn is None:
        return None, []
    params = {a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs}
    if fn.args.vararg:
        params.add(fn.args.vararg.arg)
    if fn.args.kwarg:
        params.add(fn.args.kwarg.arg)
    consts = _module_constants(tree)
    assigns: dict[str, list[ast.AST]] = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    assigns.setdefault(t.id, []).append(n.value)
    lo, hi = f.start_line - 2, f.end_line + 2
    roots: list[ast.AST] = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Call) and lo <= n.lineno <= hi:
            attr = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            if attr in SINK_ATTRS and n.args:
                roots.append(n.args[0])
    if not roots:
        roots = [n for n in ast.walk(fn) if isinstance(n, ast.Assign) and lo <= n.lineno <= hi]
    if not roots:
        return None, []
    sources: list[str] = []
    unknown = False
    seen: set[str] = set()
    work = list(roots)
    while work:
        node = work.pop()
        text = ast.unparse(node) if hasattr(ast, "unparse") else ""
        if any(tc in text for tc in TAINT_CALLS):
            sources.append(text[:60])
        for name in (x.id for x in ast.walk(node) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)):
            if name in seen:
                continue
            seen.add(name)
            if name in params:
                sources.append(f"parameter '{name}'")
            elif name in assigns:
                work.extend(assigns[name])
            elif name in consts or name.isupper():
                continue
            elif name in BUILTINS:
                continue
            else:
                unknown = True
        for call in (x for x in ast.walk(node) if isinstance(x, ast.Call)):
            fname = ast.unparse(call.func)
            if fname not in ("str", "int", "len", "format", "join") and not fname.endswith((".format", ".join")):
                unknown = True
    if sources:
        return True, sorted(set(sources))
    return (None if unknown else False), []


def analyse(source: str, f: Finding) -> dict:
    path = f.file_path.replace("\\", "/")
    ev = f.evidence or ""
    out: dict = {"is_test": bool(TEST_PATH_RE.search(path)), "mitigations": [], "tainted": None, "sources": [],
                 "security_context": False, "placeholder": False}
    if "usedforsecurity=False" in ev.replace(" ", ""):
        out["mitigations"].append("usedforsecurity=False marks a non-security hash use")
    if re.search(r"Loader\s*=\s*yaml\.(C)?SafeLoader", ev):
        out["mitigations"].append("yaml SafeLoader")
    if "shlex.quote" in ev:
        out["mitigations"].append("shlex.quote escaping")
    if f.concept in ("sql-injection", "command-injection", "code-injection"):
        out["tainted"], out["sources"] = _taint(source, f)
    if f.concept == "weak-random":
        lines = source.splitlines()
        window = "\n".join(lines[max(0, f.start_line - 15): f.end_line + 2]).lower()
        out["security_context"] = bool(SECURITY_RE.search(window) or SECURITY_RE.search(path.lower()))
    if f.concept == "hardcoded-secret":
        out["placeholder"] = bool(PLACEHOLDER_RE.search(ev)) or "os.environ" in ev or "getenv" in ev
    return out


def deterministic_safe(sa: dict, concept: str | None) -> bool:
    """True when deterministic analysis alone supports rejecting the finding."""
    return bool(sa.get("is_test") or sa.get("mitigations") or sa.get("tainted") is False or sa.get("placeholder")
                or (concept == "weak-random" and not sa.get("security_context")))


def safe_reason(sa: dict, concept: str | None) -> str:
    reasons = []
    if sa.get("is_test"):
        reasons.append("test code (fixture values are not production secrets or attack surface)")
    reasons += sa.get("mitigations") or []
    if sa.get("tainted") is False:
        reasons.append("the query/command is built only from constants; no user-controlled input reaches it")
    if sa.get("placeholder"):
        reasons.append("value is a placeholder or read from the environment")
    if concept == "weak-random" and not sa.get("security_context"):
        reasons.append("random value is not used in a security context")
    return "; ".join(reasons) or "deterministic analysis"
