"""CodeGuardian built-in Python rules (AST based). Deterministic, offline, always available.

It complements Semgrep/Bandit/Ruff (and covers for them when a binary is unavailable). Rules are
syntactic on purpose: reachability and mitigations are judged later by the Code Validation Agent.
"""
from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from common.models import Finding
from mcp_servers.analysis_mcp.normalisers.base import make_finding, snippet

SECRET_NAME_RE = re.compile(r"(passw(or)?d|passwd|pwd|secret|api_?key|access_?key|private_?key|auth_?token|"
                            r"token|credential|signing_key)", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r"^(|x+|\*+|changeme|change-me|example|dummy|test|none|null|<.*>|\$\{.*\}|%\(.*\)s)$",
                            re.IGNORECASE)
TEXT_SECRET_PATTERNS = [
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private-key", re.compile(r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("generic-secret-assignment", re.compile(
        r"""(?i)\b(password|passwd|secret|api_key|apikey|token|access_key)\b\s*[:=]\s*['"]?([^\s'"#]{8,})""")),
]
SQL_SINKS = {"execute", "executemany", "executescript", "raw", "mogrify"}
SUBPROCESS_FUNCS = {"run", "call", "Popen", "check_output", "check_call", "getoutput", "getstatusoutput"}
RANDOM_FUNCS = {"random", "randint", "choice", "choices", "randrange", "getrandbits", "sample", "shuffle", "uniform"}
COMPOUND = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)

RULES: dict[str, tuple[str, str, str]] = {
    # rule id: (concept, title, explanation)
    "CG-PY-001": ("sql-injection", "SQL query built with string formatting",
                  "The SQL statement is assembled with string formatting/concatenation; if any interpolated value "
                  "is user-controlled an attacker can change the query."),
    "CG-PY-002": ("command-injection", "Shell command built from dynamic input",
                  "A shell command is executed with dynamic content; shell metacharacters in the input allow "
                  "arbitrary command execution."),
    "CG-PY-003": ("code-injection", "eval/exec on dynamic input",
                  "Dynamic code evaluation executes whatever the input contains."),
    "CG-PY-004": ("insecure-deserialization", "Insecure deserialisation",
                  "Deserialising untrusted bytes with pickle/marshal/yaml.load can execute arbitrary code."),
    "CG-PY-005": ("weak-hash", "Weak hash algorithm (MD5/SHA-1)",
                  "MD5 and SHA-1 are broken for security purposes (collisions, fast brute force of passwords)."),
    "CG-PY-006": ("hardcoded-secret", "Hard-coded credential",
                  "A credential is embedded in source code; anyone with repository access can use it and it "
                  "cannot be rotated without a code change."),
    "CG-PY-007": ("weak-random", "Non-cryptographic random generator",
                  "The random module is predictable and must not be used for tokens, passwords or keys."),
    "CG-PY-008": ("tls-verify-disabled", "TLS certificate verification disabled",
                  "verify=False disables certificate checks and enables man-in-the-middle attacks."),
    "CG-PY-009": ("debug-enabled", "Debug mode enabled",
                  "Running with debug=True exposes an interactive debugger and stack traces."),
    "CG-PY-010": ("insecure-tempfile", "Insecure temporary file (mktemp)",
                  "tempfile.mktemp is race-prone; another process can create the file first."),
    "CG-PY-101": ("off-by-one", "Off-by-one loop bound",
                  "The loop iterates to len(x) inclusive, so the last iteration indexes past the end and raises "
                  "IndexError."),
    "CG-PY-102": ("resource-leak", "Resource opened without being closed",
                  "The resource is opened outside a context manager and never closed, leaking file descriptors "
                  "or connections."),
    "CG-PY-103": ("null-dereference", "Possible None dereference",
                  "The call can return None (no match / missing key) but its result is dereferenced directly, "
                  "raising AttributeError."),
    "CG-PY-104": ("mutable-default", "Mutable default argument",
                  "The default container is created once and shared across calls, so state leaks between calls."),
    "CG-PY-105": ("swallowed-exception", "Exception silently swallowed",
                  "The exception handler discards the error, hiding failures and making debugging impossible."),
    "CG-PY-106": ("literal-identity", "Identity comparison with a literal",
                  "`is` compares object identity, not value; the result depends on interning."),
    "CG-PY-107": ("syntax-error", "Syntax error", "The module cannot be parsed."),
    "CG-PY-201": ("long-function", "Function is too long", "Long functions are hard to read, test and change."),
    "CG-PY-202": ("too-many-params", "Too many parameters", "Many parameters signal a missing abstraction."),
    "CG-PY-203": ("complexity", "High cyclomatic complexity", "Many branches make the function hard to test."),
    "CG-PY-204": ("unused-import", "Unused import", "The imported name is never used."),
    "CG-PY-205": ("unused-variable", "Unused local variable", "The variable is assigned but never read."),
    "CG-PY-206": ("star-import", "Wildcard import", "Star imports pollute the namespace and hide dependencies."),
    "CG-PY-207": ("global-statement", "Use of global statement", "Mutable global state couples functions."),
    "CG-PY-208": ("dead-code", "Unreachable code", "Code after return/raise never executes."),
    "CG-PY-209": ("naming", "Non-PEP 8 name", "Inconsistent naming hurts readability."),
    "CG-PY-210": ("duplicate-code", "Duplicated code block", "The same logic is implemented more than once."),
    "CG-PY-211": ("deep-nesting", "Excessively deep nesting", "Deeply nested blocks are hard to follow."),
}

MAX_STATEMENTS, MAX_PARAMS, MAX_COMPLEXITY, MAX_NESTING = 50, 5, 10, 4


@dataclass
class Hit:
    rule: str
    line: int
    end: int
    title: str | None = None
    message: str | None = None
    extra: dict = field(default_factory=dict)


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    if isinstance(node, ast.Call):
        return _dotted(node.func) + "()"
    return ""


def _is_dynamic_string(node: ast.AST) -> bool:
    """f-string with placeholders, '%' formatting, '+' concatenation with a str, or str.format()."""
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return isinstance(node.left, (ast.Constant, ast.JoinedStr)) and isinstance(getattr(node.left, "value", ""), str)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return any(isinstance(s, (ast.Constant, ast.JoinedStr)) and isinstance(getattr(s, "value", ""), str)
                   or _is_dynamic_string(s) for s in (node.left, node.right)) and not (
            isinstance(node.left, ast.Constant) and isinstance(node.right, ast.Constant))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return isinstance(node.func.value, ast.Constant)
    return False


def _kw(call: ast.Call, name: str) -> ast.AST | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _const_true(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _complexity(fn: ast.AST) -> int:
    c = 1
    for n in ast.walk(fn):
        if isinstance(n, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler, ast.Assert)):
            c += 1
        elif isinstance(n, ast.BoolOp):
            c += len(n.values) - 1
        elif isinstance(n, ast.comprehension):
            c += 1 + len(n.ifs)
        elif isinstance(n, ast.match_case):
            c += 1
    return c


def _count_statements(body: list[ast.stmt]) -> int:
    total = 0
    for st in body:
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            total += 1
            continue
        total += 1
        for attr in ("body", "orelse", "finalbody"):
            total += _count_statements(getattr(st, attr, []) or [])
        for h in getattr(st, "handlers", []) or []:
            total += 1 + _count_statements(h.body)
    return total


class _FunctionChecker:
    def __init__(self, fn: ast.FunctionDef | ast.AsyncFunctionDef, hits: list[Hit]) -> None:
        self.fn = fn
        self.hits = hits
        self.assigned: dict[str, ast.AST] = {}

    def run(self) -> None:
        fn = self.fn
        args = fn.args
        params = [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs if a.arg not in ("self", "cls")]
        if len(params) > MAX_PARAMS:
            self.hits.append(Hit("CG-PY-202", fn.lineno, fn.lineno,
                                 message=f"'{fn.name}' takes {len(params)} parameters (max {MAX_PARAMS})."))
        stmts = _count_statements(fn.body)
        if stmts > MAX_STATEMENTS:
            self.hits.append(Hit("CG-PY-201", fn.lineno, fn.lineno,
                                 message=f"'{fn.name}' has {stmts} statements (max {MAX_STATEMENTS})."))
        cx = _complexity(fn)
        if cx > MAX_COMPLEXITY:
            self.hits.append(Hit("CG-PY-203", fn.lineno, fn.lineno,
                                 message=f"'{fn.name}' has cyclomatic complexity {cx} (max {MAX_COMPLEXITY})."))
        if not (fn.name.startswith("__") and fn.name.endswith("__")) and re.search(r"[A-Z]", fn.name):
            self.hits.append(Hit("CG-PY-209", fn.lineno, fn.lineno,
                                 message=f"Function '{fn.name}' should be snake_case."))
        for d in args.defaults + [d for d in args.kw_defaults if d is not None]:
            if isinstance(d, (ast.List, ast.Dict, ast.Set)) or (
                    isinstance(d, ast.Call) and _dotted(d.func) in ("list", "dict", "set")):
                self.hits.append(Hit("CG-PY-104", d.lineno, d.lineno,
                                     message=f"Mutable default argument in '{fn.name}'."))
        self._nesting(fn.body, 1)
        self._unused_locals()
        self._resource_leaks()

    def _nesting(self, body: list[ast.stmt], depth: int) -> bool:
        for st in body:
            if isinstance(st, COMPOUND):
                if depth > MAX_NESTING:
                    self.hits.append(Hit("CG-PY-211", st.lineno, st.lineno,
                                         message=f"Nesting depth {depth} in '{self.fn.name}' (max {MAX_NESTING})."))
                    return True
                for attr in ("body", "orelse", "finalbody"):
                    block = getattr(st, attr, []) or []
                    # an `elif` is an If inside orelse: keep it at the same depth
                    is_elif = attr == "orelse" and isinstance(st, ast.If) and len(block) == 1 \
                        and isinstance(block[0], ast.If)
                    if self._nesting(block, depth if is_elif else depth + 1):
                        return True
                for h in getattr(st, "handlers", []) or []:
                    if self._nesting(h.body, depth + 1):
                        return True
        return False

    def _unused_locals(self) -> None:
        stores: dict[str, int] = {}
        loads: set[str] = set()
        nonlocal_names: set[str] = set()
        for n in ast.walk(self.fn):
            if isinstance(n, (ast.Global, ast.Nonlocal)):
                nonlocal_names.update(n.names)
            elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                stores.setdefault(n.targets[0].id, n.lineno)
            elif isinstance(n, (ast.AnnAssign, ast.AugAssign)) and isinstance(n.target, ast.Name):
                if isinstance(n, ast.AugAssign):
                    loads.add(n.target.id)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                loads.add(n.id)
        for name, line in stores.items():
            if name not in loads and not name.startswith("_") and name not in nonlocal_names:
                self.hits.append(Hit("CG-PY-205", line, line, message=f"Local variable '{name}' is never used."))

    def _resource_leaks(self) -> None:
        with_ctx = {id(item.context_expr) for n in ast.walk(self.fn) if isinstance(n, (ast.With, ast.AsyncWith))
                    for item in n.items}
        closed, escaped = set(), set()
        for n in ast.walk(self.fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "close" \
                    and isinstance(n.func.value, ast.Name):
                closed.add(n.func.value.id)
            elif isinstance(n, (ast.Return, ast.Yield)) and n.value is not None:
                escaped.update(x.id for x in ast.walk(n.value) if isinstance(x, ast.Name))
            elif isinstance(n, ast.With):
                escaped.update(x.id for item in n.items for x in ast.walk(item.context_expr) if isinstance(x, ast.Name))
            elif isinstance(n, ast.Call) and _dotted(n.func).endswith("closing"):
                escaped.update(x.id for x in ast.walk(n) if isinstance(x, ast.Name))
        for n in ast.walk(self.fn):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) \
                    and isinstance(n.value, ast.Call) and id(n.value) not in with_ctx:
                callee = _dotted(n.value.func)
                if callee in ("open", "io.open", "sqlite3.connect", "socket.socket", "urllib.request.urlopen",
                              "urlopen", "psycopg2.connect", "tarfile.open", "zipfile.ZipFile"):
                    name = n.targets[0].id
                    if name not in closed and name not in escaped:
                        self.hits.append(Hit("CG-PY-102", n.lineno, n.lineno,
                                             message=f"'{name}' from {callee}() is never closed."))


class _Visitor(ast.NodeVisitor):
    def __init__(self, hits: list[Hit]) -> None:
        self.hits = hits
        self.func_assigned: list[dict[str, ast.AST]] = [{}]

    # -- functions -------------------------------------------------------------
    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        _FunctionChecker(node, self.hits).run()
        self.func_assigned.append({})
        self.generic_visit(node)
        self.func_assigned.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # noqa: N815

    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: N802
        if "_" in node.name.strip("_") or node.name[:1].islower():
            self.hits.append(Hit("CG-PY-209", node.lineno, node.lineno,
                                 message=f"Class '{node.name}' should use CapWords."))
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:  # noqa: N802
        self.hits.append(Hit("CG-PY-207", node.lineno, node.lineno, message=f"global {', '.join(node.names)}"))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
        if any(a.name == "*" for a in node.names):
            self.hits.append(Hit("CG-PY-206", node.lineno, node.lineno, message=f"from {node.module} import *"))

    def _block(self, body: list[ast.stmt]) -> None:
        for i, st in enumerate(body[:-1]):
            if isinstance(st, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
                nxt = body[i + 1]
                self.hits.append(Hit("CG-PY-208", nxt.lineno, getattr(nxt, "end_lineno", nxt.lineno) or nxt.lineno,
                                     message="Statement after return/raise is unreachable."))
                break

    def generic_visit(self, node: ast.AST) -> None:
        for attr in ("body", "orelse", "finalbody"):
            b = getattr(node, attr, None)
            if isinstance(b, list) and b and isinstance(b[0], ast.stmt):
                self._block(b)
        super().generic_visit(node)

    # -- assignments (secrets + taint of SQL strings) ---------------------------
    def visit_Assign(self, node: ast.Assign) -> None:  # noqa: N802
        for t in node.targets:
            name = t.id if isinstance(t, ast.Name) else t.attr if isinstance(t, ast.Attribute) else None
            if name:
                self.func_assigned[-1][name] = node.value
                if SECRET_NAME_RE.search(name) and isinstance(node.value, ast.Constant) \
                        and isinstance(node.value.value, str) and len(node.value.value) >= 8 \
                        and not PLACEHOLDER_RE.match(node.value.value) and " " not in node.value.value:
                    self.hits.append(Hit("CG-PY-006", node.lineno, node.lineno,
                                         message=f"'{name}' is assigned a literal credential.",
                                         extra={"secret": node.value.value}))
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:  # noqa: N802
        if all(isinstance(s, (ast.Pass, ast.Continue)) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
               for s in node.body):
            self.hits.append(Hit("CG-PY-105", node.lineno, node.body[-1].lineno,
                                 message="Exception caught and discarded."))
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:  # noqa: N802
        for op, right in zip(node.ops, node.comparators, strict=False):
            if isinstance(op, (ast.Is, ast.IsNot)) and isinstance(right, ast.Constant) \
                    and right.value is not None and not isinstance(right.value, bool) and right.value is not ...:
                self.hits.append(Hit("CG-PY-106", node.lineno, node.lineno))
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:  # noqa: N802
        it = node.iter
        if isinstance(it, ast.Call) and _dotted(it.func) == "range" and it.args:
            upper = it.args[-1] if len(it.args) <= 2 else it.args[1]
            if isinstance(upper, ast.BinOp) and isinstance(upper.op, ast.Add) and isinstance(upper.left, ast.Call) \
                    and _dotted(upper.left.func) == "len" and isinstance(upper.right, ast.Constant) \
                    and upper.right.value == 1 and upper.left.args:
                seq = _dotted(upper.left.args[0])
                idx = node.target.id if isinstance(node.target, ast.Name) else None
                indexed = any(isinstance(n, ast.Subscript) and _dotted(n.value) == seq
                              and isinstance(n.slice, ast.Name) and n.slice.id == idx for n in ast.walk(node))
                if indexed:
                    self.hits.append(Hit("CG-PY-101", node.lineno, node.lineno,
                                         message=f"range(len({seq}) + 1) indexes {seq}[len({seq})]."))
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:  # noqa: N802
        v = node.value
        if isinstance(v, ast.Call):
            callee = _dotted(v.func)
            if callee in ("re.match", "re.search", "re.fullmatch") and node.attr in (
                    "group", "groups", "groupdict", "start", "end", "span"):
                self.hits.append(Hit("CG-PY-103", node.lineno, node.lineno,
                                     message=f"{callee}() returns None when nothing matches."))
            elif isinstance(v.func, ast.Attribute) and v.func.attr == "get" and len(v.args) == 1 \
                    and not v.keywords and node.attr not in ("get",):
                self.hits.append(Hit("CG-PY-103", node.lineno, node.lineno,
                                     message=f"{callee}() returns None for a missing key."))
        self.generic_visit(node)

    # -- calls --------------------------------------------------------------------
    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        callee = _dotted(node.func)
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else callee
        first = node.args[0] if node.args else None
        if attr in SQL_SINKS and first is not None:
            src = first
            if isinstance(first, ast.Name):
                src = self.func_assigned[-1].get(first.id, first)
            if _is_dynamic_string(src):
                self.hits.append(Hit("CG-PY-001", node.lineno, getattr(node, "end_lineno", node.lineno) or node.lineno))
        if callee in ("os.system", "os.popen", "commands.getoutput") and first is not None \
                and not isinstance(first, ast.Constant):
            self.hits.append(Hit("CG-PY-002", node.lineno, node.lineno))
        elif callee.startswith("subprocess.") and attr in SUBPROCESS_FUNCS and _const_true(_kw(node, "shell")) \
                and first is not None and not isinstance(first, ast.Constant):
            self.hits.append(Hit("CG-PY-002", node.lineno, node.lineno))
        if callee in ("eval", "exec") and first is not None and not isinstance(first, ast.Constant):
            self.hits.append(Hit("CG-PY-003", node.lineno, node.lineno))
        if callee in ("pickle.loads", "pickle.load", "cPickle.loads", "marshal.loads", "marshal.load", "dill.loads",
                      "yaml.unsafe_load", "shelve.open"):
            self.hits.append(Hit("CG-PY-004", node.lineno, node.lineno))
        elif callee == "yaml.load":
            loader = _kw(node, "Loader") or (node.args[1] if len(node.args) > 1 else None)
            if loader is None or "Safe" not in _dotted(loader):
                self.hits.append(Hit("CG-PY-004", node.lineno, node.lineno))
        if callee in ("hashlib.md5", "hashlib.sha1") or (
                callee == "hashlib.new" and isinstance(first, ast.Constant)
                and str(first.value).lower() in ("md5", "sha1")):
            self.hits.append(Hit("CG-PY-005", node.lineno, node.lineno))
        if callee.startswith("random.") and attr in RANDOM_FUNCS:
            self.hits.append(Hit("CG-PY-007", node.lineno, node.lineno))
        if callee.split(".")[0] in ("requests", "httpx", "session") and _kw(node, "verify") is not None \
                and isinstance(_kw(node, "verify"), ast.Constant) and _kw(node, "verify").value is False:
            self.hits.append(Hit("CG-PY-008", node.lineno, node.lineno))
        if attr == "run" and _const_true(_kw(node, "debug")):
            self.hits.append(Hit("CG-PY-009", node.lineno, node.lineno))
        if callee == "tempfile.mktemp":
            self.hits.append(Hit("CG-PY-010", node.lineno, node.lineno))
        for kw in node.keywords:
            if kw.arg and SECRET_NAME_RE.search(kw.arg) and isinstance(kw.value, ast.Constant) \
                    and isinstance(kw.value.value, str) and len(kw.value.value) >= 8 \
                    and not PLACEHOLDER_RE.match(kw.value.value):
                self.hits.append(Hit("CG-PY-006", kw.value.lineno, kw.value.lineno,
                                     message=f"Literal credential passed as '{kw.arg}'.",
                                     extra={"secret": kw.value.value}))
        self.generic_visit(node)


def _unused_imports(tree: ast.Module, rel: str) -> list[Hit]:
    if rel.endswith("__init__.py"):
        return []
    imported: dict[str, int] = {}
    for st in tree.body:
        if isinstance(st, ast.Import):
            for a in st.names:
                imported[(a.asname or a.name).split(".")[0]] = st.lineno
        elif isinstance(st, ast.ImportFrom) and st.module != "__future__":
            for a in st.names:
                if a.name != "*":
                    imported[a.asname or a.name] = st.lineno
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    exported: set[str] = set()
    for st in tree.body:
        if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in st.targets):
            exported |= {e.value for e in ast.walk(st.value) if isinstance(e, ast.Constant)}
    return [Hit("CG-PY-204", line, line, message=f"'{name}' imported but unused.")
            for name, line in imported.items() if name not in used and name not in exported]


def analyse_source(rel: str, source: str) -> tuple[list[Hit], list[tuple[str, int, str]]]:
    """Return rule hits and function body hashes (for cross-file duplicate detection)."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [Hit("CG-PY-107", exc.lineno or 1, exc.lineno or 1, message=str(exc.msg))], []
    hits: list[Hit] = []
    _Visitor(hits).visit(tree)
    hits += _unused_imports(tree, rel)
    bodies = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and _count_statements(n.body) >= 5:
            digest = hashlib.sha1("".join(ast.dump(s, include_attributes=False) for s in n.body).encode()).hexdigest()
            bodies.append((digest, n.lineno, n.name))
    # de-duplicate identical hits (e.g. a call visited twice)
    seen, uniq = set(), []
    for h in hits:
        k = (h.rule, h.line)
        if k not in seen:
            seen.add(k)
            uniq.append(h)
    return uniq, bodies


def analyse_repo(base: Path, files: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    body_index: dict[str, tuple[str, int, str]] = {}
    for rel in sorted(files):
        p = base / rel
        try:
            source = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        lines = source.splitlines()
        if rel.endswith(".py"):
            hits, bodies = analyse_source(rel, source)
            for digest, line, name in bodies:
                if digest in body_index:
                    first = body_index[digest]
                    hits.append(Hit("CG-PY-210", line, line,
                                    message=f"'{name}' duplicates '{first[2]}' ({first[0]}:{first[1]})."))
                else:
                    body_index[digest] = (rel, line, name)
        else:
            hits = _text_secrets(lines)
        for h in hits:
            concept, title, expl = RULES[h.rule]
            ev = snippet(lines, h.line, h.end, 3)
            if h.extra.get("secret"):
                from common.evidence import mask_secret

                ev = mask_secret(ev, h.extra["secret"])
            findings.append(make_finding("cg-rules", h.rule, concept, h.title or title, rel, h.line, h.end, ev,
                                         f"{expl} {h.message or ''}".strip(), level="high" if concept in (
                                             "sql-injection", "command-injection") else None))
    return findings


def _text_secrets(lines: list[str]) -> list[Hit]:
    hits = []
    for i, ln in enumerate(lines, 1):
        for name, pat in TEXT_SECRET_PATTERNS:
            m = pat.search(ln)
            if m:
                secret = m.group(m.lastindex) if m.lastindex else m.group(0)
                if name == "generic-secret-assignment" and PLACEHOLDER_RE.match(secret):
                    continue
                hits.append(Hit("CG-PY-006", i, i, message=f"Pattern: {name}.", extra={"secret": secret}))
                break
    return hits
