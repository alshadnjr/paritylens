import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  timeout: 60_000,
  workers: process.env.CI ? 2 : 3,
  reporter: process.env.CI ? "github" : "line",
  use: { baseURL: "http://localhost:4173/paritylens/", permissions: [] },
  webServer: { command: "npm run preview", url: "http://localhost:4173/paritylens/", reuseExistingServer: !process.env.CI },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
    { name: "firefox", use: { ...devices["Desktop Firefox"] } },
    { name: "webkit", use: { ...devices["Desktop Safari"] } },
    { name: "iphone", use: { ...devices["iPhone 15"] } },
  ],
});
