import { defineConfig } from "@playwright/test"

export default defineConfig({
  testDir: "tests/e2e",
  workers: 1,
  timeout: 90_000,
  reporter: "list",
  use: {
    baseURL: process.env.MIRANA_E2E_ORIGIN,
    channel: process.platform === "win32" ? "msedge" : "chromium",
    headless: true,
    actionTimeout: 10_000,
    viewport: { width: 1440, height: 900 },
    locale: "fa-IR",
    colorScheme: "light",
  },
})
