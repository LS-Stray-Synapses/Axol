// Runs once before the e2e tests: create a test admin in the throwaway e2e
// database and log in, keeping the session cookie for every test.

import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { test as setup, expect } from "@playwright/test";
import { E2E_DATA, E2E_PASSWORD, E2E_STATE, E2E_USER, REPO } from "./env";

// Create the admin, and give them one memory line (the Memory tab test reads it).
const SEED = `
import sys
from pathlib import Path
from modules.accounts import Accounts
from modules.userspace import UserSpace
data = Path(sys.argv[1])
a = Accounts(data / "axol.db")
user = a.by_name(sys.argv[2]) or a.create_user(sys.argv[2], sys.argv[3], "admin")
space = UserSpace(data, data / "workspace", user.id)
space.ensure()
space.memory_file.write_text("- The user is learning how agent harnesses work.\\n")
`;

setup("create the test admin and log in", async ({ request }) => {
  mkdirSync(E2E_DATA, { recursive: true });
  execFileSync(
    `${REPO}/.venv/bin/python`,
    ["-c", SEED,
      E2E_DATA, E2E_USER, E2E_PASSWORD],
    { cwd: REPO },
  );
  const r = await request.post("/api/login", { data: { username: E2E_USER, password: E2E_PASSWORD } });
  expect(r.status()).toBe(200);
  await request.storageState({ path: E2E_STATE });
});
