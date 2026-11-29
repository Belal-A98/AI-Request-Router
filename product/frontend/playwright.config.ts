import { defineConfig } from "@playwright/test";
import { fileURLToPath } from "node:url";
const evidence = (name: string) =>
  fileURLToPath(new URL(`../../.local/test-results/${name}`, import.meta.url));
const baseURL = process.env.AIRR_E2E_URL ?? "http://127.0.0.1:18765";
if (!["127.0.0.1", "localhost"].includes(new URL(baseURL).hostname))
  throw new Error("E2E requires an isolated local synthetic deployment");
export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  retries: 0,
  timeout: 30000,
  reporter: [
    ["list"],
    ["json", { outputFile: evidence("browser-results.json") }],
  ],
  outputDir: evidence("playwright-artifacts"),
  use: {
    baseURL,
    headless: true,
    trace: "off",
    video: "off",
    screenshot: "only-on-failure",
    launchOptions: {
      executablePath: process.env.AIRR_BROWSER_EXECUTABLE,
      args: ["--no-sandbox"],
    },
  },
});
