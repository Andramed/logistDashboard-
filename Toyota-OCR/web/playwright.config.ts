import { defineConfig } from "@playwright/test";
import { existsSync } from "node:fs";

const python =
  process.platform === "win32"
    ? ".venv/Scripts/python.exe"
    : ".venv/bin/python";
export default defineConfig({
  testMatch: "**/*.spec.ts",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:5174",
    launchOptions: {
      executablePath: existsSync("/usr/bin/chromium")
        ? "/usr/bin/chromium"
        : undefined,
    },
  },
  webServer: [
    {
      cwd: "..",
      command:
        python +
        " -B -c \"from mock_server import Handler, HTTPServer; HTTPServer(('127.0.0.1',8766),Handler).serve_forever()\"",
      port: 8766,
      env: { TOYOTA_OCR_DATA: "data/ui-tests" },
    },
    { command: "npm run dev -- --mode e2e", url: "http://127.0.0.1:5174" },
  ],
});
