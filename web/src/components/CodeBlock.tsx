import { useMemo, useState } from "react";
import { resolveLang, THEME, useHighlighter } from "./highlight";

/** Copy by selecting a hidden text box: works on plain-http pages too. */
export function copyWithSelection(text: string): boolean {
  const box = document.createElement("textarea");
  box.value = text;
  box.setAttribute("readonly", "");
  box.style.position = "fixed";
  box.style.opacity = "0";
  document.body.appendChild(box);
  box.select();
  try {
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    box.remove();
  }
}

export function CodeBlock({ code, lang }: { code: string; lang?: string | undefined }) {
  const hl = useHighlighter();
  const shikiLang = resolveLang(lang);
  const [copied, setCopied] = useState(false);

  // Tokens are plain {content, color} objects; we render them as <span>s.
  const lines = useMemo(() => {
    if (!hl || !shikiLang) return null;
    try {
      return hl.codeToTokens(code, { lang: shikiLang, theme: THEME }).tokens;
    } catch {
      return null;
    }
  }, [hl, shikiLang, code]);

  async function copy() {
    // The Clipboard API only exists on secure pages (https or localhost). Over
    // Meshnet the UI is plain http, so fall back to the older copy command.
    try {
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(code);
      else if (!copyWithSelection(code)) throw new Error("copy refused");
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="group relative my-2 overflow-hidden rounded-md border border-border bg-[#0b0e14]">
      <div className="flex items-center justify-between border-b border-border px-3 py-1 text-xs text-muted">
        <span>{lang ?? "text"}</span>
        <button type="button" onClick={copy} className="rounded px-1.5 py-0.5 hover:bg-raised hover:text-fg">
          {copied ? "copied ✓" : "copy"}
        </button>
      </div>
      <pre className="overflow-x-auto p-3 font-mono text-[0.85em] leading-snug text-[#e1e4e8]">
        <code>
          {lines
            ? lines.map((line, i) => (
                <span key={i} className="block min-h-[1lh]">
                  {line.map((tok, j) => (
                    <span key={j} style={{ color: tok.color }}>
                      {tok.content}
                    </span>
                  ))}
                </span>
              ))
            : code}
        </code>
      </pre>
    </div>
  );
}
