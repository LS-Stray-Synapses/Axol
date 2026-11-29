import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Slot } from "../slots";
import { useStore } from "../store";
import { ContextMeter } from "./ContextMeter";
import { selectModel, stopTurn, submitUserMessage } from "../wiring";

export function Composer() {
  const running = useStore((s) => s.running);
  const connected = useStore((s) => s.connection === "open");
  const models = useStore((s) => s.models ?? []);
  const selectedModel = useStore((s) => s.selectedModel ?? "");
  const modelState = useStore((s) => s.modelStatus?.[s.selectedModel]);
  const usage = useStore((s) => s.usage);
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  // Models the server doesn't report on (Ollama) have no state: never block them.
  const modelNotReady = modelState !== undefined && modelState !== "ready";
  const disabled = running || !connected || modelNotReady;

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 240)}px`;
  }, [text]);

  useEffect(() => {
    if (!disabled) box.current?.focus();
  }, [disabled]);

  function send() {
    if (submitUserMessage(text)) setText("");
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  }

  return (
    <div className="border-t border-border bg-panel px-4 py-3">
      {connected && modelNotReady && (
        <p data-model-status={modelState} className="mx-auto mb-2 max-w-3xl text-sm text-muted">
          {modelState === "loading"
            ? "Waking the model… it can answer in a few seconds."
            : "The model server isn't reachable yet. Axol keeps trying."}
        </p>
      )}
      <div className="mx-auto flex max-w-3xl items-end gap-2">
        <Slot name="composer.actions" max={2} menuPlacement="up" className="flex items-center gap-1 pb-1.5" />

        <select
          value={selectedModel}
          onChange={(e) => selectModel(e.target.value)}
          className="h-10 rounded-md border border-border bg-bg px-2 text-sm"
          aria-label="Model"
        >
          {models.length === 0 ? (<option value="">Loading models…</option>):
            (
              models.map((model: { name: string; label: string }) => (
                <option key={model.name} value={model.name}>
                  {model.name}
                </option>
            ))
          )}
        </select>

        <textarea
          ref={box}
          data-composer
          rows={1}
          value={text}
          disabled={disabled}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={
            !connected
              ? "Not connected…"
              : modelNotReady
                ? "Waiting for the model…"
                : running
                ? "Agent is working…"
                : "Message (Enter to send, Shift+Enter for newline)"
          }
          className="min-h-[2.5rem] flex-1 resize-none rounded-md border border-border bg-bg px-3 py-2 outline-none focus:border-accent disabled:opacity-60"
        />

        <ContextMeter usage={usage} />

        {running ? (
          <button
            type="button"
            data-stop
            onClick={stopTurn}
            className="h-10 rounded-md border border-danger/60 px-4 text-danger hover:bg-danger/10"
          >
            Stop
          </button>
        ) : (
          <button
            type="button"
            data-send
            onClick={send}
            disabled={disabled || !text.trim()}
            className="h-10 rounded-md bg-accent px-4 font-medium text-bg disabled:opacity-40"
          >
            Send
          </button>
        )}
      </div>
    </div>
  );
}