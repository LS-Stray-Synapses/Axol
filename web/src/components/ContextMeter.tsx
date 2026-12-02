import type { Usage } from "../contract";
import { Popover } from "./Popover";

// How full the model's context window got in this chat's last answer, as a ring next to
// Send. Pressing it shows the numbers. The chat's whole history is sent with every message,
// so the ring fills as the chat grows; past full, the model can't take this chat any more.

const R = 7;
const AROUND = 2 * Math.PI * R;
const STROKE = { none: "stroke-border", ok: "stroke-ok", warn: "stroke-accent", full: "stroke-danger" } as const;
const FILL = { none: "bg-border", ok: "bg-ok", warn: "bg-accent", full: "bg-danger" } as const;

type Level = keyof typeof STROKE;

function levelOf(share: number | undefined): Level {
  if (share === undefined) return "none";
  return share >= 0.9 ? "full" : share >= 0.7 ? "warn" : "ok";
}

export function ContextMeter({ usage }: { usage: Usage | undefined }) {
  const used = usage?.context_tokens;
  const size = usage?.context_window;
  const share = used !== undefined && size ? used / size : undefined;
  const level = levelOf(share);
  const percent = share === undefined ? 0 : Math.round(share * 100);

  const name =
    used === undefined
      ? "context window: no numbers yet"
      : share === undefined
        ? `context window: ${used.toLocaleString()} tokens`
        : `context window ${percent}% full`;

  const ring = (
    <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden className="block -rotate-90">
      <circle cx="10" cy="10" r={R} fill="none" strokeWidth="3" className="stroke-border" />
      <circle
        cx="10" cy="10" r={R} fill="none" strokeWidth="3" strokeLinecap="round"
        className={STROKE[level]}
        strokeDasharray={AROUND}
        strokeDashoffset={AROUND * (1 - Math.min(1, share ?? 0))}
      />
    </svg>
  );

  return (
    <div data-context data-level={level} className="flex h-10 items-center">
      <Popover label={ring} title={name} placement="up" align="right">
        <div className="w-64 px-1.5 py-1 text-xs">
          <p className="mb-1.5 font-medium text-fg">Context window</p>
          {used === undefined ? (
            <p className="text-muted">No numbers yet: they appear after the model's next answer in this chat.</p>
          ) : (
            <>
              {share !== undefined && (
                <span className="mb-1.5 block h-1.5 w-full overflow-hidden rounded-full bg-raised">
                  <span className={`block h-full ${FILL[level]}`} style={{ width: `${Math.min(100, percent)}%` }} />
                </span>
              )}
              <p className="font-mono text-fg">
                {size
                  ? `${used.toLocaleString()} of ${size.toLocaleString()} tokens · ${percent}%`
                  : `${used.toLocaleString()} tokens (the model server didn't say how many fit)`}
              </p>
              <p className="mt-1.5 text-muted">
                The most this chat filled the model's window in its last answer. The whole chat is
                sent with every message, so it grows as the chat goes on; when it's full, start a new chat.
              </p>
              <p className="mt-1.5 text-muted">
                That answer: the model read {usage!.input_tokens.toLocaleString()} and wrote{" "}
                {usage!.output_tokens.toLocaleString()} tokens over all its calls, thinking included.
              </p>
            </>
          )}
        </div>
      </Popover>
    </div>
  );
}
