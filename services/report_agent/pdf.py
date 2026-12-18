"""PDF rendering with ReportLab (pure Python; no browser or GTK dependency)."""
from __future__ import annotations

import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

SEV_COLORS = {"critical": "#e11d48", "major": "#f97316", "minor": "#eab308", "info": "#0ea5e9"}
INK, MUTED, ACCENT = colors.HexColor("#0f172a"), colors.HexColor("#475569"), colors.HexColor("#0891b2")


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), style)


def render_pdf(r: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title="CodeGuardian AI report", author="CodeGuardian AI")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], textColor=INK, fontSize=20, spaceAfter=4)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=ACCENT, fontSize=13, spaceBefore=10, spaceAfter=4)
    body = ParagraphStyle("body", parent=ss["BodyText"], fontSize=9, leading=12, textColor=INK, alignment=TA_LEFT)
    small = ParagraphStyle("small", parent=body, fontSize=8, textColor=MUTED)
    code = ParagraphStyle("code", parent=ss["Code"], fontSize=7.5, leading=9.5, backColor=colors.HexColor("#f1f5f9"),
                          borderPadding=4, textColor=INK)
    scan, summ = r["scan"], r["summary"]
    els = [_p("CodeGuardian AI — Security & Quality Report", h1),
           _p(f"{scan.get('repo_url')} @ {scan.get('ref') or 'default'} ({scan.get('commit', '')[:12]}) · "
              f"{scan.get('mode', 'full')} scan · {scan.get('generated_at')}", small), Spacer(1, 6)]

    els.append(_p("1. Executive summary", h2))
    gate = scan.get("gate")
    rows = [["Overall risk", summ["risk_rating"], "Total findings", summ["total"]],
            ["Blocking", summ["blocking"], "New / existing / fixed", f"{summ['new']} / {summ['existing']} / {summ['fixed']}"],
            ["Model", scan.get("model", ""), "Gate", (gate or {}).get("decision", "n/a")]]
    rows += [[s.capitalize(), summ["by_severity"][s], c.replace("_", " ").capitalize(), summ["by_category"][c]]
             for s, c in zip(["critical", "major", "minor", "info"], ["vulnerability", "bug", "error", "code_smell"],
                             strict=False)]
    t = Table(rows, colWidths=[35 * mm, 50 * mm, 45 * mm, 48 * mm])
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("TEXTCOLOR", (0, 0), (0, -1), MUTED),
                           ("TEXTCOLOR", (2, 0), (2, -1), MUTED), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")),
                           ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc"))]))
    els += [t]

    sc = r["scope"]
    els.append(_p("2. Scope and method", h2))
    els.append(_p(f"Files: {sc['files_scanned']} scanned of {sc['files_total']}; skipped {len(sc['files_skipped'])}. "
                  f"Tools: {', '.join(f'{k} ({v})' for k, v in sc['tools'].items())}. "
                  f"LLM-reviewed files: {len(sc['llm_reviewed_files'])}. Knowledge: {', '.join(sc['knowledge_sources'])}. "
                  f"Limits: {', '.join(f'{k}={v}' for k, v in sc['limits'].items())}.", body))

    els.append(_p("3. Findings overview — top risky files", h2))
    if r["top_risky_files"]:
        tt = Table([["File", "Score", "Findings"]] + [[x["file"], x["score"], x["findings"]] for x in r["top_risky_files"]],
                   colWidths=[120 * mm, 25 * mm, 33 * mm])
        tt.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1"))]))
        els.append(tt)

    els.append(_p("4. Detailed findings", h2))
    for f in r["findings"]:
        col = SEV_COLORS.get(f["severity"], "#64748b")
        head = Paragraph(f'<font color="{col}"><b>{f["severity"].upper()}</b></font> &nbsp;<b>{escape(f["id"])}: '
                         f'{escape(f["title"])}</b>', body)
        meta = _p(f"{f['category']} · confidence {f.get('confidence', 0):.2f} · {f['file_path']} lines "
                  f"{f['start_line']}–{f['end_line']} · {f.get('cwe') or ''} {f.get('owasp') or ''} · "
                  f"tools: {', '.join(f.get('tools', []))} · {f.get('status') or ''}", small)
        block = [head, meta, Preformatted(f["evidence"][:800], code), _p(f["explanation"], body),
                 _p("Fix: " + f["suggested_fix"], body)]
        if f.get("fix_example"):
            block.append(Preformatted(f["fix_example"][:600], code))
        if f.get("citations"):
            block.append(_p("Sources: " + "; ".join(c.get("title") or c.get("source") for c in f["citations"]), small))
        block.append(Spacer(1, 6))
        els.append(KeepTogether(block))

    els.append(_p("5. Suppressed findings", h2))
    els.append(_p("\n".join(f"{x['finding']['title']} ({x['finding']['file_path']}:{x['finding']['start_line']}) — "
                            f"{x['decision']} by {x['user']} at {x['decided_at']}: {x['reason']}"
                            for x in r["suppressed"]) or "None.", body))
    by_id = {f["id"]: f for f in r["findings"]}
    els.append(_p("6. Dependency and secret scan", h2))
    els.append(_p("\n".join(f"{i}: {by_id[i]['title']}" for i in r["dependencies"] + r["secrets"]) or "None.", body))
    els.append(_p("7. Code quality", h2))
    els.append(_p(", ".join(f"{k}: {v}" for k, v in r["code_quality"]["by_concept"].items()) or "No code smells.", body))
    els.append(_p("8. Recommendations", h2))
    for key, label in (("fix_first", "Fix first"), ("fix_next", "Fix next"), ("backlog", "Backlog")):
        ids = r["recommendations"][key]
        els.append(_p(f"{label}: " + (", ".join(f"{i} {by_id[i]['title']}" for i in ids) or "none"), body))
    els.append(_p("9. Validation record", h2))
    v = r.get("validation")
    if v:
        els.append(_p(f"Status: {v['status']} by {v['validator']} at {v['validated_at']}", body))
        els.append(_p("\n".join(f"{'PASS' if c['passed'] else 'FAIL'} {c['name']}: {c['details']}" for c in v["checks"]),
                      small))
    else:
        els.append(_p("Not validated.", body))
    els.append(_p("Appendix — limitations", h2))
    els.append(_p("\n".join("• " + x for x in r["appendix"]["limitations"]), small))
    doc.build(els)
    return buf.getvalue()
