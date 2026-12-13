import { defineConfig } from "@playwright/test";

// Starts the FastAPI service (dev sign-in, throwaway SQLite) and the built Next.js app, then runs the smoke tests.
const chromiumPath = process.env.PLAYWRIGHT_CHROMIUM_PATH;

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  retries: 0,
  use: {
    baseURL: "http://localhost:3100",
    trace: "off",
    ...(chromiumPath ? { launchOptions: { executablePath: chromiumPath } } : {}),
  },
  webServer: [
    {
      command: "cd .. && rm -f /tmp/spendguard-e2e.sqlite && SPENDGUARD_DEV_AUTH=on SPENDGUARD_SQLITE=/tmp/spendguard-e2e.sqlite python3 -m uvicorn api.index:app --port 8100",
      url: "http://127.0.0.1:8100/api/py/health",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "SPENDGUARD_API_URL=http://127.0.0.1:8100 npm run build && npx next start -p 3100",
      url: "http://localhost:3100",
      reuseExistingServer: false,
      timeout: 300_000,
    },
  ],
});
