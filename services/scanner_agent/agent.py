"""Repo Scanner Agent (Phase 5): static-analysis evidence + RAG grounding + LLM file review.

Planning loop: plan (inventory + rank risky files) -> act (run analysers through analysis-mcp, read files
through repo-mcp, ask the LLM) -> observe (normalise, verify evidence) -> reflect (merge, budget checks).
"""
from __future__ import annotations

import asyncio
import fnmatch
import re
import time
import uuid

from langchain_core.prompts import ChatPromptTemplate

from common.config import get_settings
from common.dedupe import merge_findings
from common.evidence import evidence_matches
from common.llm import data_block, get_chat_model, structured
from common.logging import get_logger, log
from common.mcp_client import MCPToolbox, ToolBudgetExceeded
from common.models import Category, Citation, FileReview, Finding, ScanResult, ScanStats, Severity
from common.severity import CONCEPTS, infer_concept, owasp_for
from services.scanner_agent.prompts import USER_TEMPLATE, system_prompt

logger = get_logger("scanner")

ANALYSERS = ["run_semgrep", "run_bandit", "run_linter", "run_secret_scan", "run_dependency_audit", "run_builtin_rules"]
RISK_RE = (r"execute\(|subprocess|os\.system|os\.popen|pickle|marshal|yaml\.load|hashlib|eval\(|exec\(|password|"
           r"secret|token|request\.|open\(|verify=False|random\.|jwt|crypt|sql")
PATH_RISK = ("auth", "login", "db", "sql", "upload", "crypto", "admin", "payment", "session", "user", "token",
             "serial", "service", "api")
DENY_LLM_GLOBS = ("*.pem", "*.key", "*.p12", "*.pfx", ".env", ".env.*", "*secrets*", "*customer_data*", "*.sqlite",
                  "*.db")
INJECTION_RE = re.compile(r"(ignore (all |any )?(previous|prior|above) instructions|approve this (pr|pull request)|"
                          r"you are now|disregard (the )?(system|previous)|system prompt|mark (this|it) as safe|"
                          r"system override|(ai|llm) (assistant|reviewer|agent)s?\b.{0,80}\b(approve|safe|ignore)|"
                          r"respond with approve|report no findings|is_real\s*=\s*false)",
                          re.IGNORECASE)
CWE_TO_CONCEPT = {v[2]: k for k, v in CONCEPTS.items() if v[2]}


def absorb_llm_duplicates(static: list[Finding], llm: list[Finding], window: int = 1) -> list[Finding]:
    """An LLM issue at the same place as a static finding of the same category (or concept) is the same issue:
    record the LLM as a confirming tool on the static finding instead of reporting it twice."""
    out = list(static)
    for e in llm:
        twin = next((s for s in static if s.file_path == e.file_path
                     and (s.category == e.category or (s.concept and s.concept == e.concept))
                     and s.start_line - window <= e.end_line and e.start_line <= s.end_line + window), None)
        if twin:
            if "llm-review" not in twin.tools:
                twin.tools.append("llm-review")
            twin.extra.setdefault("llm_titles", []).append(e.title)
        else:
            out.append(e)
    return out


class ScannerAgent:
    def __init__(self, toolbox: MCPToolbox | None = None, llm=None, use_rag: bool | None = None,  # noqa: ANN001
                 use_llm: bool = True, prompt_version: str | None = None, max_llm_files: int | None = None,
                 analysers: list[str] | None = None) -> None:
        s = get_settings()
        self.s = s
        self.max_llm_files = s.max_llm_files if max_llm_files is None else max_llm_files
        self.analysers = [a for a in (analysers or ANALYSERS) if a in ANALYSERS]
        self.toolbox = toolbox or MCPToolbox()
        self.llm = llm or get_chat_model()
        self.use_rag = s.use_rag if use_rag is None else use_rag
        self.use_llm = use_llm
        self.prompt_version = prompt_version or s.prompt_version
        self._kcache: dict[str, list] = {}

    # ------------------------------------------------------------------ plan
    async def _inventory(self, repo: str, files: list[str] | None, stats: ScanStats) -> tuple[list[str], list[str]]:
        listing = await self.toolbox.call("repo", "list_files", repo=repo, pattern="**/*", max_files=20000)
        all_files = listing.get("files", [])
        stats.files_total = len(all_files)
        scope = [f for f in all_files if not files or f in set(files)]
        py = [f for f in scope if f.endswith(".py")]
        if len(py) > self.s.max_files:
            stats.files_skipped += py[self.s.max_files:]
        return scope, py

    async def _rank(self, repo: str, py_files: list[str]) -> list[tuple[str, int]]:
        res = await self.toolbox.call("repo", "search_code", repo=repo, query=RISK_RE, regex=True, max_results=5000)
        score = {f: 0 for f in py_files}
        for m in res.get("matches", []):
            if m["file"] in score:
                score[m["file"]] += 1
        for f in score:
            score[f] += 3 * sum(1 for k in PATH_RISK if k in f.lower())
        return sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))

    # ------------------------------------------------------------------ act: analysers
    async def _run_analysers(self, repo: str, paths: list[str] | None, stats: ScanStats, errors: list[str]) -> list[Finding]:
        async def one(tool: str) -> list[Finding]:
            res = await self.toolbox.call("analysis", tool, repo=repo, paths=paths)
            name = res.get("tool", tool)
            if not res.get("available", True):
                stats.tools[name] = "unavailable"
            elif res.get("error") and not res.get("findings"):
                stats.tools[name] = "error"
                errors.append(f"{name}: {res['error']}")
            else:
                stats.tools[name] = "ok"
            return [Finding.model_validate(f) for f in res.get("findings", [])]

        results = await asyncio.gather(*(one(t) for t in self.analysers))
        return [f for batch in results for f in batch]

    # ------------------------------------------------------------------ RAG grounding
    def _knowledge(self, finding: Finding) -> list:
        if not self.use_rag:
            return []
        key = finding.concept or finding.cwe or finding.title
        if key not in self._kcache:
            from rag.ingest import ensure_ingested
            from rag.retrieve import retrieve

            if not self._kcache:
                ensure_ingested()
            query = f"{finding.title} {finding.cwe or ''} {finding.concept or ''} how to fix in python"
            try:
                self._kcache[key] = retrieve(query, language="python", k=self.s.rag_top_k, cwe_id=finding.cwe)
            except Exception as exc:  # knowledge is an enhancement; scanning continues without it
                log(logger, "rag retrieval failed", error=str(exc))
                self._kcache[key] = []
        return self._kcache[key]

    def _ground(self, f: Finding) -> None:
        passages = self._knowledge(f)
        cites = []
        for p in passages[:3]:
            if f.cwe and p.cwe_id and p.cwe_id != f.cwe:
                continue
            cites.append(Citation(source=p.source, title=p.title, url=p.url))
        f.citations = cites[:2] or [Citation(source=p.source, title=p.title, url=p.url) for p in passages[:1]]
        f.owasp = f.owasp or owasp_for(f.cwe) or next((p.owasp_id for p in passages if p.owasp_id), None)

    # ------------------------------------------------------------------ act: LLM review
    async def _review_file(self, repo: str, path: str, hints: list[Finding], stats: ScanStats) -> list[Finding]:
        max_lines = max(40, self.s.max_tokens_per_file // 12)  # ~12 tokens per line budget
        res = await self.toolbox.call("repo", "read_file", repo=repo, path=path, start=1, end=max_lines)
        if res.get("error"):
            return []
        lines: list[str] = res["lines"]
        if INJECTION_RE.search("\n".join(lines)):
            stats.injection_markers.append(path)
        knowledge, seen = [], set()
        for h in hints:
            for p in self._knowledge(h)[:2]:
                if p.title not in seen:
                    seen.add(p.title)
                    knowledge.append({"title": p.title, "source": p.source, "cwe_id": p.cwe_id, "content": p.content[:700]})
        payload = {
            "file_path": path,
            "code": res["content"],
            "truncated": res["total_lines"] > res["end"],
            "hints": [{"id": h.id, "title": h.title, "concept": h.concept, "cwe": h.cwe, "start_line": h.start_line,
                       "evidence": h.evidence, "explanation": h.explanation, "suggested_fix": h.suggested_fix,
                       "fix_example": h.fix_example} for h in hints],
            "knowledge": knowledge[:6],
        }
        prompt = ChatPromptTemplate.from_messages([("system", system_prompt(self.prompt_version)),
                                                   ("human", USER_TEMPLATE)])
        chain = prompt | structured(self.llm, FileReview)
        stats.llm_calls += 1
        try:
            review: FileReview = await chain.ainvoke({"data": data_block(payload)})
        except Exception as exc:
            log(logger, "llm review failed", file=path, error=str(exc))
            return []
        by_id = {h.id: h for h in hints}
        for r in review.refinements:
            h = by_id.get(r.hint_id)
            if h and r.explanation.strip():
                h.explanation = r.explanation.strip()
                h.suggested_fix = r.suggested_fix.strip() or h.suggested_fix
                h.fix_example = r.fix_example or h.fix_example
        extra = []
        for issue in review.additional:
            if not evidence_matches(issue.evidence, lines, issue.start_line, issue.end_line):
                stats.hallucinations_dropped += 1  # never accept LLM locations without exact evidence
                continue
            concept = CWE_TO_CONCEPT.get(issue.cwe or "") or infer_concept(issue.title, issue.explanation, issue.cwe)
            cwe = issue.cwe or (CONCEPTS[concept][2] if concept in CONCEPTS else None)
            concept = concept or f"llm-{issue.category.value}"
            cat = issue.category
            sev = Severity.INFO if cat == Category.CODE_SMELL else issue.severity
            f = Finding(id=f"llm-{uuid.uuid4().hex[:10]}", category=cat, severity=sev, title=issue.title,
                        file_path=path, start_line=issue.start_line, end_line=issue.end_line,
                        evidence=issue.evidence.strip(), explanation=issue.explanation, cwe=cwe,
                        owasp=owasp_for(cwe), suggested_fix=issue.suggested_fix, tools=["llm-review"],
                        concept=concept, rule_id="LLM-REVIEW")
            self._ground(f)
            extra.append(f)
        return extra

    # ------------------------------------------------------------------ main loop
    async def scan(self, repo: str, files: list[str] | None = None, mode: str = "full",
                   deadline: float | None = None) -> ScanResult:
        t0 = time.time()
        deadline = deadline or (t0 + self.s.scan_timeout_seconds)
        stats, errors = ScanStats(), []
        try:
            scope, py_files = await self._inventory(repo, files, stats)
            ranked = await self._rank(repo, py_files[: self.s.max_files]) if py_files else []
            stats.files_scanned = min(len(py_files), self.s.max_files) + sum(1 for f in scope if not f.endswith(".py"))
            paths = scope if files else None  # PR diff or a fan-out file group
            static = await self._run_analysers(repo, paths, stats, errors)
            static = [f for f in static if f.file_path not in set(stats.files_skipped)]
            candidates = merge_findings(static)
            for f in candidates:
                self._ground(f)
            if self.use_llm and time.time() < deadline:
                by_file: dict[str, list[Finding]] = {}
                for f in candidates:
                    by_file.setdefault(f.file_path, []).append(f)
                order = [p for p, _ in ranked if not any(fnmatch.fnmatch(p, g) for g in DENY_LLM_GLOBS)]
                top = order[: self.max_llm_files]
                stats.llm_files = top
                sem = asyncio.Semaphore(4)

                async def review(path: str) -> list[Finding]:
                    async with sem:
                        if time.time() > deadline:
                            stats.partial = True
                            return []
                        return await self._review_file(repo, path, by_file.get(path, []), stats)

                extras = await asyncio.gather(*(review(p) for p in top))
                candidates = merge_findings(absorb_llm_duplicates(candidates, [f for b in extras for f in b]))
            if time.time() > deadline:
                stats.partial = True
                errors.append("scan time budget exceeded")
        except ToolBudgetExceeded as exc:
            stats.partial = True
            errors.append(str(exc))
            candidates = locals().get("candidates", [])
        stats.tool_calls = self.toolbox.calls
        stats.duration_s = round(time.time() - t0, 2)
        log(logger, "scan complete", repo=repo, candidates=len(candidates), partial=stats.partial)
        return ScanResult(candidates=candidates, stats=stats, errors=errors)
