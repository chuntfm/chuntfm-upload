import { defineConfig } from "@playwright/test";

// Runs the browser tests against the static page in ../page, served locally.
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  outputDir: "./results",
  use: {
    baseURL: "http://localhost:8765",
    channel: "chrome",
  },
  webServer: {
    command: "python3 -m http.server -d ../page 8765",
    url: "http://localhost:8765",
    reuseExistingServer: true,
  },
});
