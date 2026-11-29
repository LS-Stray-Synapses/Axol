import type { Usage } from "../contract";

const LEVEL_COLOR = { ok: "bg-ok", warn: "bg-accent", full: "bg-danger" } as const;

/** How full the model's context window got in the last turn. Past it, the model can't be
 * called with this chat, so it warns from 70% and turns red from 90%. */
export function ContextMeter({ usage }: { usage: Usage }) {
  const used = usage.context_tokens;
  if (used === undefined) return null;
  const size = usage.context_window;
  const share = size ? used / size : 0;
  const level = share >= 0.9 ? "full" : share >= 0.7 ? "warn" : "ok";
  const title = size
    ? `context window: the last turn filled ${used.toLocaleString()} of the model's ${size.toLocaleString()} tokens (${Math.round(share * 100)}%)`
    : `context window: the last turn filled ${used.toLocaleString()} tokens (the model server didn't say how many fit)`;

  return (
    <span data-context data-level={level} title={title} className="flex shrink-0 items-center gap-1.5 font-mono text-xs text-muted">
      context {used.toLocaleString()}
      {size !== undefined && <> / {size.toLocaleString()}</>}
      {size !== undefined && (
        <span className="inline-block h-1.5 w-14 overflow-hidden rounded-full bg-raised">
          <span className={`block h-full ${LEVEL_COLOR[level]}`} style={{ width: `${Math.min(100, share * 100)}%` }} />
        </span>
      )}
    </span>
  );
}
