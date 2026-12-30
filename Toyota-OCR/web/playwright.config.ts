import { defineConfig } from "@playwright/test";
import { existsSync } from "node:fs";

const python =
  process.platform === "win32"
    ? ".venv\\Scripts\\python.exe"
    : ".venv/bin/python";
export default defineConfig({
  testMatch: "**/*.spec.ts",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:5174",
    launchOptions: {
      executablePath:
        process.env.TOYOTA_TEST_BROWSER ||
        (existsSync("/usr/bin/chromium") ? "/usr/bin/chromium" : undefined),
    },
  },
  webServer: [
    {
      cwd: "..",
      command: python + " -B ui_test_server.py",
      port: 8766,
    },
    { command: "npm run dev -- --mode e2e", url: "http://127.0.0.1:5174" },
    {
      command:
        "npm run build && cd .. && " +
        python +
        " -B ui_test_server.py --private",
      port: 8767,
    },
    // Referințele, observațiile și accesul simulat rămân izolate de celelalte probe.
    {
      cwd: "..",
      command: python + " -B ui_test_server.py --dkv-points",
      port: 8768,
    },
    {
      cwd: "..",
      command: python + " -B ui_test_server.py --compact",
      port: 8769,
    },
  ],
});
