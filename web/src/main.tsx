import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { fetchMe, setCurrentUser } from "./auth";
import { onConnectionChange } from "./backend";
import { registerBuiltins } from "./builtin";
import { AuthScreen } from "./components/AuthScreens";
import { initConversations, STORAGE_KEY } from "./conversations";
import { createServerStorage, loadConversationState, saveConversationState } from "./serverStorage";
import { startConnection, wire } from "./wiring";
import "./index.css";

const root = createRoot(document.getElementById("root")!);
const render = (node: ReactNode) => root.render(<StrictMode>{node}</StrictMode>);

/** Chats saved in this browser before accounts existed: offer them to the account once. */
function legacyChats(saved: string | null): string | null {
  let old: string | null = null;
  try {
    old = window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return saved;
  }
  if (!old || saved) return saved;
  if (!window.confirm("This browser still has chats from before accounts. Move them into your account?")) return saved;
  window.localStorage.removeItem(STORAGE_KEY);
  return old;
}

async function start() {
  // Nothing runs before we know who this is: no socket, no chats, no plugins.
  const me = await fetchMe();
  if (me.kind === "out") {
    render(<AuthScreen setupNeeded={me.setup} />);
    return;
  }
  setCurrentUser(me.user);
  const saved = legacyChats(await loadConversationState());

  // Order matters a little: subscribe before connecting, so not even the first
  // event can slip past the store.
  wire();
  initConversations(createServerStorage(STORAGE_KEY, saved, saveConversationState)); // before connecting
  registerBuiltins(me.user.role);
  startConnection();

  // Logged out somewhere else, expired, or removed by an admin: the socket closes,
  // and if /api/me agrees, back to the login screen.
  onConnectionChange((state) => {
    if (state !== "closed") return;
    void fetchMe().then((m) => {
      if (m.kind === "out") window.location.replace("/");
    });
  });

  if (import.meta.env.DEV) {
    // Dynamic import: debug.ts (and its self-test) is left out of production builds.
    void import("./debug").then((m) => m.installDebug());
  }
  render(<App />);
}

void start();
