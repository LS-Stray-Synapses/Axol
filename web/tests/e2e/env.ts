// Where the e2e run keeps its throwaway harness data (never your dev data).
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
export const E2E_DATA = resolve(REPO, "web/test-results/e2e-data");
export const E2E_STATE = resolve(REPO, "web/test-results/e2e-auth.json");
export const E2E_USER = "e2e";
export const E2E_PASSWORD = "e2e test password";
export const HARNESS_PORT = 8010;
export const UI_PORT = 5180;
