import { defineConfig, devices } from "@playwright/test";

// Two copies of the production build: one wired to the real API, one to a closed port.
const api = process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000";

const server = (port: number, apiUrl: string) => ({
  command: "npm run start",
  url: `http://127.0.0.1:${port}/api/health`,
  env: { PORT: String(port), HOSTNAME: "127.0.0.1", API_INTERNAL_URL: apiUrl },
  reuseExistingServer: false,
});

export default defineConfig({
  testDir: "./e2e",
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: "list",
  use: { ...devices["Desktop Chrome"], baseURL: "http://127.0.0.1:3100" },
  webServer: [server(3100, api), server(3101, "http://127.0.0.1:9")],
});
