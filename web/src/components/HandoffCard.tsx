import { useState } from "react";
import { cancelHandoff, sendHandoff } from "../backend";

export function HandoffCard({ id, text }: { id: string; text: string }) {
  const [draft, setDraft] = useState(text);

  return (
    <div data-handoff-card className="my-2 rounded-md border border-border bg-panel text-sm">
      <div className="px-3 py-1.5 font-medium">Research result</div>
      <textarea
        className="block w-full resize-y border-t border-border/60 bg-transparent px-3 py-2 font-mono text-xs"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        rows={8}
      />
      <div className="flex justify-end gap-2 border-t border-border/60 px-3 py-2">
        <button type="button" onClick={() => cancelHandoff(id)}>
          Cancel
        </button>
        <button type="button" onClick={() => sendHandoff(id, draft)}>
          Send
        </button>
      </div>
    </div>
  );
}