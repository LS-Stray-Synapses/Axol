// Built-ins register through the same slots API as plugins (with owner
// "core"), which keeps us honest: if a built-in needs something the slot API
// can't do, a plugin couldn't do it either.

import { useState } from "react";
import type { Undo } from "../../plugin-api";
import type { Role } from "../auth";
import { AccountMenu } from "../components/AccountMenu";
import { register } from "../slots";
import { ChatsTab } from "./ChatsTab";
import { MemoryTab } from "./MemoryTab";
import { PeopleTab } from "./PeopleTab";
import { PluginsTab } from "./PluginsTab";
import { ToolsTab } from "./ToolsTab";
import { WorkspaceTab } from "./WorkspaceTab";

function ThemeToggle() {
  const [light, setLight] = useState(() => document.documentElement.dataset.theme === "light");
  function toggle() {
    const next = !light;
    if (next) document.documentElement.dataset.theme = "light";
    else delete document.documentElement.dataset.theme;
    setLight(next);
  }
  return (
    <button type="button" onClick={toggle} title="toggle theme" className="rounded px-1.5 text-muted hover:text-fg">
      {light ? "☾" : "☀"}
    </button>
  );
}

export function registerBuiltins(role: Role = "user"): Undo {
  const undos = [
    register("sidebar.tabs", { id: "chats", title: "Chats", order: 0, render: ChatsTab }),
    register("sidebar.tabs", { id: "workspace", title: "Workspace", order: 25, render: WorkspaceTab }),
    register("sidebar.tabs", { id: "memory", title: "Memory", order: 10, render: MemoryTab }),
    register("sidebar.tabs", { id: "tools", title: "Tools", order: 20, render: ToolsTab }),
    register("sidebar.tabs", { id: "plugins", title: "Plugins", order: 30, render: PluginsTab }),
    register("header.actions", { id: "theme", order: 1000, render: ThemeToggle }),
    register("header.actions", { id: "account", order: 1100, render: AccountMenu }),
  ];
  // Admins also get People. (The server checks every people.* call anyway.)
  if (role === "admin") undos.push(register("sidebar.tabs", { id: "people", title: "People", order: 40, render: PeopleTab }));
  return () => undos.forEach((u) => u());
}
