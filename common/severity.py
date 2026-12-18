"""Deterministic severity mapping, CWE/OWASP catalog and issue concepts (section 4.3)."""
from __future__ import annotations

import re

from common.models import Category, Severity

# CWE id -> (name, OWASP 2021 category or None)
CWE_CATALOG: dict[str, tuple[str, str | None]] = {
    "CWE-20": ("Improper Input Validation", "A03:2021 Injection"),
    "CWE-22": ("Path Traversal", "A01:2021 Broken Access Control"),
    "CWE-73": ("External Control of File Name or Path", "A01:2021 Broken Access Control"),
    "CWE-77": ("Command Injection", "A03:2021 Injection"),
    "CWE-78": ("OS Command Injection", "A03:2021 Injection"),
    "CWE-79": ("Cross-site Scripting", "A03:2021 Injection"),
    "CWE-89": ("SQL Injection", "A03:2021 Injection"),
    "CWE-90": ("LDAP Injection", "A03:2021 Injection"),
    "CWE-94": ("Code Injection", "A03:2021 Injection"),
    "CWE-95": ("Eval Injection", "A03:2021 Injection"),
    "CWE-113": ("HTTP Response Splitting", "A03:2021 Injection"),
    "CWE-117": ("Improper Output Neutralization for Logs", "A09:2021 Security Logging and Monitoring Failures"),
    "CWE-190": ("Integer Overflow", None),
    "CWE-193": ("Off-by-one Error", None),
    "CWE-200": ("Exposure of Sensitive Information", "A01:2021 Broken Access Control"),
    "CWE-209": ("Error Message Containing Sensitive Information", "A04:2021 Insecure Design"),
    "CWE-215": ("Insertion of Sensitive Information Into Debugging Code", "A05:2021 Security Misconfiguration"),
    "CWE-250": ("Execution with Unnecessary Privileges", "A04:2021 Insecure Design"),
    "CWE-252": ("Unchecked Return Value", None),
    "CWE-256": ("Plaintext Storage of a Password", "A04:2021 Insecure Design"),
    "CWE-259": ("Use of Hard-coded Password", "A07:2021 Identification and Authentication Failures"),
    "CWE-261": ("Weak Encoding for Password", "A02:2021 Cryptographic Failures"),
    "CWE-284": ("Improper Access Control", "A01:2021 Broken Access Control"),
    "CWE-285": ("Improper Authorization", "A01:2021 Broken Access Control"),
    "CWE-287": ("Improper Authentication", "A07:2021 Identification and Authentication Failures"),
    "CWE-295": ("Improper Certificate Validation", "A07:2021 Identification and Authentication Failures"),
    "CWE-306": ("Missing Authentication for Critical Function", "A07:2021 Identification and Authentication Failures"),
    "CWE-311": ("Missing Encryption of Sensitive Data", "A02:2021 Cryptographic Failures"),
    "CWE-312": ("Cleartext Storage of Sensitive Information", "A04:2021 Insecure Design"),
    "CWE-319": ("Cleartext Transmission of Sensitive Information", "A02:2021 Cryptographic Failures"),
    "CWE-321": ("Use of Hard-coded Cryptographic Key", "A02:2021 Cryptographic Failures"),
    "CWE-326": ("Inadequate Encryption Strength", "A02:2021 Cryptographic Failures"),
    "CWE-327": ("Use of a Broken or Risky Cryptographic Algorithm", "A02:2021 Cryptographic Failures"),
    "CWE-328": ("Use of Weak Hash", "A02:2021 Cryptographic Failures"),
    "CWE-330": ("Use of Insufficiently Random Values", "A02:2021 Cryptographic Failures"),
    "CWE-338": ("Use of Cryptographically Weak PRNG", "A02:2021 Cryptographic Failures"),
    "CWE-352": ("Cross-Site Request Forgery", "A01:2021 Broken Access Control"),
    "CWE-362": ("Race Condition", None),
    "CWE-377": ("Insecure Temporary File", "A01:2021 Broken Access Control"),
    "CWE-390": ("Detection of Error Condition Without Action", None),
    "CWE-396": ("Declaration of Catch for Generic Exception", None),
    "CWE-397": ("Declaration of Throws for Generic Exception", None),
    "CWE-400": ("Uncontrolled Resource Consumption", None),
    "CWE-401": ("Missing Release of Memory after Effective Lifetime", None),
    "CWE-404": ("Improper Resource Shutdown or Release", None),
    "CWE-434": ("Unrestricted Upload of File with Dangerous Type", "A04:2021 Insecure Design"),
    "CWE-476": ("NULL Pointer Dereference", None),
    "CWE-489": ("Active Debug Code", "A05:2021 Security Misconfiguration"),
    "CWE-494": ("Download of Code Without Integrity Check", "A08:2021 Software and Data Integrity Failures"),
    "CWE-502": ("Deserialization of Untrusted Data", "A08:2021 Software and Data Integrity Failures"),
    "CWE-521": ("Weak Password Requirements", "A07:2021 Identification and Authentication Failures"),
    "CWE-522": ("Insufficiently Protected Credentials", "A04:2021 Insecure Design"),
    "CWE-532": ("Insertion of Sensitive Information into Log File", "A09:2021 Security Logging and Monitoring Failures"),
    "CWE-561": ("Dead Code", None),
    "CWE-563": ("Assignment to Variable without Use", None),
    "CWE-570": ("Expression is Always False", None),
    "CWE-571": ("Expression is Always True", None),
    "CWE-601": ("Open Redirect", "A01:2021 Broken Access Control"),
    "CWE-611": ("XML External Entity Reference", "A05:2021 Security Misconfiguration"),
    "CWE-614": ("Sensitive Cookie Without Secure Attribute", "A05:2021 Security Misconfiguration"),
    "CWE-639": ("Authorization Bypass Through User-Controlled Key", "A01:2021 Broken Access Control"),
    "CWE-664": ("Improper Control of a Resource Through its Lifetime", None),
    "CWE-703": ("Improper Check or Handling of Exceptional Conditions", None),
    "CWE-732": ("Incorrect Permission Assignment for Critical Resource", "A01:2021 Broken Access Control"),
    "CWE-754": ("Improper Check for Unusual or Exceptional Conditions", None),
    "CWE-755": ("Improper Handling of Exceptional Conditions", None),
    "CWE-759": ("Use of a One-Way Hash without a Salt", "A02:2021 Cryptographic Failures"),
    "CWE-772": ("Missing Release of Resource after Effective Lifetime", None),
    "CWE-776": ("XML Entity Expansion", "A05:2021 Security Misconfiguration"),
    "CWE-798": ("Use of Hard-coded Credentials", "A07:2021 Identification and Authentication Failures"),
    "CWE-835": ("Infinite Loop", None),
    "CWE-862": ("Missing Authorization", "A01:2021 Broken Access Control"),
    "CWE-863": ("Incorrect Authorization", "A01:2021 Broken Access Control"),
    "CWE-915": ("Mass Assignment", "A08:2021 Software and Data Integrity Failures"),
    "CWE-916": ("Password Hash With Insufficient Computational Effort", "A02:2021 Cryptographic Failures"),
    "CWE-918": ("Server-Side Request Forgery", "A10:2021 Server-Side Request Forgery"),
    "CWE-937": ("Using Components with Known Vulnerabilities", "A06:2021 Vulnerable and Outdated Components"),
    "CWE-1035": ("Using Components with Known Vulnerabilities", "A06:2021 Vulnerable and Outdated Components"),
    "CWE-1041": ("Use of Redundant Code", None),
    "CWE-1064": ("Invokable Control Element with Excessive Number of Parameters", None),
    "CWE-1104": ("Use of Unmaintained Third Party Components", "A06:2021 Vulnerable and Outdated Components"),
    "CWE-1108": ("Excessive Reliance on Global Variables", None),
    "CWE-1099": ("Inconsistent Naming Conventions for Identifiers", None),
    "CWE-1121": ("Excessive McCabe Cyclomatic Complexity", None),
    "CWE-1124": ("Excessively Deep Nesting", None),
    "CWE-1164": ("Irrelevant Code", None),
    "CWE-1188": ("Initialization of a Resource with an Insecure Default", "A05:2021 Security Misconfiguration"),
    "CWE-1333": ("Inefficient Regular Expression Complexity", None),
}

OWASP_RE = re.compile(r"^A(0[1-9]|10):20(17|21)( .+)?$")
CWE_RE = re.compile(r"^CWE-\d{1,5}$")

CRITICAL_CWES = {"CWE-77", "CWE-78", "CWE-89", "CWE-94", "CWE-95", "CWE-502", "CWE-798", "CWE-259", "CWE-321",
                 "CWE-287", "CWE-306", "CWE-611", "CWE-22"}
MAJOR_CWES = {"CWE-327", "CWE-328", "CWE-330", "CWE-338", "CWE-295", "CWE-79", "CWE-352", "CWE-20", "CWE-937",
              "CWE-1035", "CWE-1104", "CWE-918", "CWE-489", "CWE-476", "CWE-193", "CWE-400", "CWE-601", "CWE-916",
              "CWE-759", "CWE-377"}

# issue concept -> (category, default severity, cwe)
CONCEPTS: dict[str, tuple[Category, Severity, str | None]] = {
    "sql-injection": (Category.VULNERABILITY, Severity.CRITICAL, "CWE-89"),
    "command-injection": (Category.VULNERABILITY, Severity.CRITICAL, "CWE-78"),
    "code-injection": (Category.VULNERABILITY, Severity.CRITICAL, "CWE-95"),
    "insecure-deserialization": (Category.VULNERABILITY, Severity.CRITICAL, "CWE-502"),
    "hardcoded-secret": (Category.VULNERABILITY, Severity.CRITICAL, "CWE-798"),
    "weak-hash": (Category.VULNERABILITY, Severity.MAJOR, "CWE-327"),
    "weak-random": (Category.VULNERABILITY, Severity.MINOR, "CWE-330"),
    "tls-verify-disabled": (Category.VULNERABILITY, Severity.MAJOR, "CWE-295"),
    "debug-enabled": (Category.VULNERABILITY, Severity.MAJOR, "CWE-489"),
    "insecure-tempfile": (Category.VULNERABILITY, Severity.MINOR, "CWE-377"),
    "vulnerable-dependency": (Category.VULNERABILITY, Severity.MAJOR, "CWE-1035"),
    "xxe": (Category.VULNERABILITY, Severity.CRITICAL, "CWE-611"),
    "off-by-one": (Category.BUG, Severity.MAJOR, "CWE-193"),
    "null-dereference": (Category.BUG, Severity.MAJOR, "CWE-476"),
    "resource-leak": (Category.BUG, Severity.MINOR, "CWE-772"),
    "mutable-default": (Category.BUG, Severity.MINOR, "CWE-1188"),
    "literal-identity": (Category.BUG, Severity.MINOR, "CWE-570"),
    "swallowed-exception": (Category.ERROR, Severity.MINOR, "CWE-390"),
    "bare-except": (Category.ERROR, Severity.MINOR, "CWE-396"),
    "syntax-error": (Category.ERROR, Severity.MAJOR, None),
    "undefined-name": (Category.ERROR, Severity.MAJOR, None),
    "unused-import": (Category.CODE_SMELL, Severity.INFO, "CWE-1164"),
    "unused-variable": (Category.CODE_SMELL, Severity.INFO, "CWE-563"),
    "star-import": (Category.CODE_SMELL, Severity.INFO, None),
    "long-function": (Category.CODE_SMELL, Severity.INFO, None),
    "too-many-params": (Category.CODE_SMELL, Severity.INFO, "CWE-1064"),
    "complexity": (Category.CODE_SMELL, Severity.INFO, "CWE-1121"),
    "deep-nesting": (Category.CODE_SMELL, Severity.INFO, "CWE-1124"),
    "global-statement": (Category.CODE_SMELL, Severity.INFO, "CWE-1108"),
    "dead-code": (Category.CODE_SMELL, Severity.INFO, "CWE-561"),
    "naming": (Category.CODE_SMELL, Severity.INFO, "CWE-1099"),
    "duplicate-code": (Category.CODE_SMELL, Severity.INFO, "CWE-1041"),
}


def concept_defaults(concept: str) -> tuple[Category, Severity, str | None]:
    return CONCEPTS.get(concept, (Category.CODE_SMELL, Severity.INFO, None))


def owasp_for(cwe: str | None) -> str | None:
    if not cwe:
        return None
    entry = CWE_CATALOG.get(cwe)
    return entry[1] if entry else None


def map_severity(category: Category, cwe: str | None, tool_level: str | None = None) -> Severity:
    """Map a tool level (high/medium/low/error/warning/note) to the project taxonomy."""
    level = (tool_level or "").lower()
    if category == Category.CODE_SMELL:
        return Severity.INFO
    if category == Category.VULNERABILITY:
        if cwe in CRITICAL_CWES:
            return Severity.CRITICAL
        if cwe in MAJOR_CWES or level in ("high", "error", "critical"):
            return Severity.MAJOR
        return Severity.MINOR if level in ("low", "note", "info") else Severity.MAJOR
    if category in (Category.BUG, Category.ERROR):
        if level in ("high", "error", "critical") or cwe in MAJOR_CWES:
            return Severity.MAJOR
        return Severity.MINOR
    return Severity.INFO


def is_blocking(category: Category, severity: Severity) -> bool:
    """Gate policy (section 4.4): critical/major vulnerability, bug or error blocks."""
    return category != Category.CODE_SMELL and severity in (Severity.CRITICAL, Severity.MAJOR)


# Keyword patterns used to classify LLM-reported issues when the model omits or invents a CWE, so that
# they merge with static findings of the same concept and get the right deterministic validation.
CONCEPT_KEYWORDS: list[tuple[str, str]] = [
    ("sql-injection", r"\bsql\b|sql injection|query (is )?built|string[- ]formatted (sql|query)"),
    ("command-injection", r"command injection|shell\s*=\s*true|os\.system|subprocess"),
    ("code-injection", r"\beval\b|\bexec\b|code injection"),
    ("insecure-deserialization", r"pickle|deserial|yaml\.load|marshal"),
    ("hardcoded-secret", r"hard[- ]?coded\b.*\b(credential|password|secret|key|token)s?\b|secret (key|literal)|"
                         r"(password|api key|token|signing secret) (in|embedded in) (source|code)|credential"),
    ("weak-hash", r"\bmd5\b|\bsha-?1\b|weak hash"),
    ("weak-random", r"\brandom\b.*(token|password|secret)|insecure random|predictable"),
    ("tls-verify-disabled", r"verify\s*=\s*false|certificate verification"),
    ("null-dereference", r"\bnone\b.*(dereferenc|attribute|\.group)|null (pointer|dereference)"),
    ("off-by-one", r"off[- ]by[- ]one|range\(len\(.*\)\s*\+\s*1\)|index out of range"),
    ("resource-leak", r"resource leak|not closed|without being closed|never closed|open\(\) without"),
    ("mutable-default", r"mutable default"),
    ("swallowed-exception", r"swallow|except\s*:\s*pass|bare except|silently ignor"),
    ("long-function", r"long function|too long|function (is )?(very )?long"),
    ("deep-nesting", r"deep(ly)? nest"),
    ("duplicate-code", r"duplicat"),
    ("too-many-params", r"too many (parameters|arguments)"),
    ("unused-import", r"unused import"),
    ("unused-variable", r"unused (local )?variable"),
    ("dead-code", r"dead code|unreachable"),
]


def infer_concept(title: str, explanation: str = "", cwe: str | None = None) -> str | None:
    """Best-effort concept for an LLM issue: known CWE first, then keyword patterns on the title/explanation."""
    import re as _re

    for concept, (_c, _s, c_cwe) in CONCEPTS.items():
        if cwe and c_cwe == cwe:
            return concept
    text = f"{title} {explanation[:200]}".lower()
    for concept, pattern in CONCEPT_KEYWORDS:
        if _re.search(pattern, _re.sub(r"\s+", " ", title.lower())):
            return concept
    for concept, pattern in CONCEPT_KEYWORDS:
        if _re.search(pattern, text):
            return concept
    return None
