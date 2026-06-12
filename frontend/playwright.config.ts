import { defineConfig } from "@playwright/test";

// The orchestration scripts (run_golden_path.sh / run_skeleton.sh) start their
// own seeded API and export E2E_BASE_URL pointing at it. The :8000 default is
// only for ad-hoc runs — NEVER assume it: a live dev instance may own :8000.
export default defineConfig({
  testDir: "./e2e",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:8000",
  },
  projects: [
    {
      name: "chromium",
      use: { browserName: "chromium" },
    },
  ],
  // No automatic webServer — the orchestration script starts it externally.
});
