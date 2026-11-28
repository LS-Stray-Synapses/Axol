import { defineConfig } from "@playwright/test";
import { E2E_DATA, E2E_STATE, HARNESS_PORT, UI_PORT } from "./tests/e2e/env";

// Playwright starts its own harness and Vite dev server on their own ports, with
// throwaway data (web/test-results/e2e-data), no model and no MCP servers.
// AXOL_SCENARIOS=1 makes "/scenario <name>" run scripted turns instead of a model.
// A setup step creates a test admin and logs in once; every test reuses that cookie.
export default defineConfig({
  testDir: "tests/e2e",
  timeout: 60_000,
  fullyParallel: false, // one harness, one browser page at a time keeps logs readable
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: `http://localhost:${UI_PORT}`,
    trace: "retain-on-failure",
  },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    { name: "e2e", dependencies: ["setup"], testMatch: /\.spec\.ts/, use: { storageState: E2E_STATE } },
  ],
  webServer: [
    {
      command: `rm -rf ${E2E_DATA} && mkdir -p ${E2E_DATA}/workspace && .venv/bin/uvicorn mock_server:app --port ${HARNESS_PORT}`,
      cwd: "..",
      url: `http://127.0.0.1:${HARNESS_PORT}/health`,
      reuseExistingServer: false,
      timeout: 30_000,
      env: {
        AXOL_SCENARIOS: "1",
        AXOL_JOBS: "local",                       // file tools in-process: no launcher in tests
        AXOL_DATA_DIR: E2E_DATA,
        AXOL_WORKSPACE_DIR: `${E2E_DATA}/workspace`,
        AXOL_MCP_CONFIG: "web/tests/e2e/mcp-none.json",
        AXOL_OLLAMA_URL: "",
        AXOL_LLAMA_URL: "http://127.0.0.1:9/v1",
        AXOL_ALLOWED_ORIGINS: `http://localhost:${UI_PORT},http://127.0.0.1:${UI_PORT}`,
        AXOL_PUBLIC_URL: `http://localhost:${UI_PORT}`,
      },
    },
    {
      command: `npx vite --port ${UI_PORT} --strictPort`,
      url: `http://localhost:${UI_PORT}`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: { HARNESS_BACKEND: `http://127.0.0.1:${HARNESS_PORT}` },
    },
  ],
});
