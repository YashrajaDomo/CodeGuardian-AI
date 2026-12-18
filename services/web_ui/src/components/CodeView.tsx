import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

const KEYWORDS = new Set(
  "def class return if elif else for while in not and or is None True False import from as with try except finally raise lambda yield async await pass break continue global nonlocal assert del function const let var new this null undefined true false export default".split(
    " ",
  ),
);

const TOKEN = /(#.*$|\/\/.*$)|("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)|\b(\d+(?:\.\d+)?)\b|([A-Za-z_][A-Za-z0-9_]*)(?=\s*\()|([A-Za-z_][A-Za-z0-9_]*)/g;

/** Tiny syntax tinter for evidence snippets (comments, strings, numbers, keywords, calls). */
export function tint(line: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  TOKEN.lastIndex = 0;
  let i = 0;
  while ((m = TOKEN.exec(line))) {
    if (m.index > last) out.push(line.slice(last, m.index));
    const [tok, comment, str, num, call, word] = m;
    let cls = "";
    if (comment) cls = "text-muted-foreground italic";
    else if (str) cls = "text-sev-ok";
    else if (num) cls = "text-sev-major";
    else if (call) cls = KEYWORDS.has(call) ? "text-violet font-semibold" : "text-cyan";
    else if (word && KEYWORDS.has(word)) cls = "text-violet font-semibold";
    out.push(cls ? <span key={i++} className={cls}>{tok}</span> : tok);
    last = m.index + tok.length;
    if (tok.length === 0) TOKEN.lastIndex++;
  }
  if (last < line.length) out.push(line.slice(last));
  return out;
}

export function CodeBlock({ code, startLine = 1, highlight, className, label }: { code: string; startLine?: number; highlight?: [number, number]; className?: string; label?: string }) {
  const lines = code.replace(/\n$/, "").split("\n");
  return (
    <figure className={cn("overflow-hidden rounded-[10px] border border-glass-b bg-code", className)}>
      {label && <figcaption className="border-b border-glass-b px-3 py-1 font-mono text-[11px] text-muted-foreground">{label}</figcaption>}
      <pre className="code-scroll overflow-x-auto py-2" tabIndex={0} aria-label={label ?? "Code"}>
        <code>
          {lines.map((l, i) => {
            const n = startLine + i;
            const hl = highlight && n >= highlight[0] && n <= highlight[1];
            return (
              <div key={i} className={cn("flex", hl && "bg-sev-critical/10")}>
                <span className="num w-12 shrink-0 select-none pr-3 text-right text-muted-foreground/70" aria-hidden="true">
                  {n}
                </span>
                <span className="whitespace-pre pr-4">{tint(l)}</span>
              </div>
            );
          })}
        </code>
      </pre>
    </figure>
  );
}

/** Evidence lines as removed (-, red) and the fix example as added (+, green). */
export function FixDiff({ before, after, startLine = 1, file }: { before: string; after: string; startLine?: number; file?: string }) {
  const del = before.replace(/\n$/, "").split("\n");
  const add = after.replace(/\n$/, "").split("\n");
  return (
    <figure className="overflow-hidden rounded-[10px] border border-glass-b bg-code">
      <figcaption className="flex items-center justify-between border-b border-glass-b px-3 py-1 font-mono text-[11px] text-muted-foreground">
        <span>{file ?? "suggested fix"}</span>
        <span>
          <span className="text-sev-critical">−{del.length}</span> <span className="text-sev-ok">+{add.length}</span>
        </span>
      </figcaption>
      <pre className="code-scroll overflow-x-auto py-2" tabIndex={0} aria-label="Fix diff">
        <code>
          {del.map((l, i) => (
            <div key={`d${i}`} className="flex bg-sev-critical/10">
              <span className="num w-10 shrink-0 select-none pr-2 text-right text-muted-foreground/70" aria-hidden="true">
                {startLine + i}
              </span>
              <span className="w-5 shrink-0 select-none text-center font-bold text-sev-critical" aria-label="removed">
                −
              </span>
              <span className="whitespace-pre pr-4 text-sev-critical">{l}</span>
            </div>
          ))}
          {add.map((l, i) => (
            <div key={`a${i}`} className="flex bg-sev-ok/10">
              <span className="num w-10 shrink-0 select-none pr-2 text-right text-muted-foreground/70" aria-hidden="true">
                {startLine + i}
              </span>
              <span className="w-5 shrink-0 select-none text-center font-bold text-sev-ok" aria-label="added">
                +
              </span>
              <span className="whitespace-pre pr-4 text-sev-ok">{l}</span>
            </div>
          ))}
        </code>
      </pre>
    </figure>
  );
}
