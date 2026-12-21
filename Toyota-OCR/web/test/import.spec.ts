import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
const example = "Folosește PDF-ul de test";
const start = "Începe recunoașterea";
test("PDF fals, dublu clic, reluare GET, rezultat și reîncărcare", async ({
  page,
}) => {
  let uploads = 0,
    starts = 0;
  page.on("request", (req) => {
    if (req.method() === "POST") {
      if (req.url().endsWith("/imports")) uploads++;
      if (req.url().endsWith("/recognize")) starts++;
    }
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/toyota/import");
  await expect(page.getByText(example)).toBeEnabled();
  await expect(page.getByText("Standard", { exact: true })).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(1440);
  await page.locator("input").setInputFiles({
    name: "Toyota-DEMO.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.0 fals"),
  });
  await expect(page.getByRole("alert")).toContainText("doar PDF-ul de test");
  expect(uploads).toBe(0);
  await page.getByText(example).click();
  await expect(page.getByText(start)).toBeEnabled();
  await expect(page.locator(".file")).toContainText("1 pagină");
  expect(starts).toBe(0);
  await page.route(/\/imports\/[^/]+$/, (route) => route.abort(), { times: 1 });
  await page.getByText(start).dblclick();
  await page.getByText("Reia citirea").click();
  await expect(page.getByText("2 ordere · 1 pagină")).toBeVisible();
  await page.reload();
  await expect(page.locator("article")).toHaveCount(2);
  expect(starts).toBe(1);
  expect(uploads).toBe(1);
});
test("mobil, buget indisponibil și drag and drop", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/budget", (route) => route.abort());
  await page.goto("/toyota/import");
  await expect(page.getByText("Buget indisponibil")).toBeVisible();
  await expect(page.getByText(example)).toBeEnabled();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  const dataTransfer = await page.evaluateHandle(
    (bytes) => {
      const dt = new DataTransfer();
      dt.items.add(
        new File([new Uint8Array(bytes)], "test.pdf", {
          type: "application/pdf",
        }),
      );
      return dt;
    },
    Array.from(readFileSync("../examples/Toyota-DEMO.pdf")),
  );
  await page.dispatchEvent(".zone", "drop", { dataTransfer });
  await expect(page.getByText("2 ordere · 1 pagină")).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
});
test("procesare externă interzisă", async ({ page }) => {
  await page.route("**/settings", (r) =>
    r.fulfill({ json: { mode: "demo", external_processing: true } }),
  );
  await page.goto("/toyota/import");
  await expect(page.getByRole("alert")).toContainText("Import blocat");
  await expect(page.getByText(example)).toBeDisabled();
});

test("fila cu un import din versiunea veche poate alege din nou PDF-ul", async ({
  page,
}) => {
  await page.addInitScript(() =>
    sessionStorage.setItem(
      "toyota.demo",
      JSON.stringify({
        id: "demo-vechi",
        name: "Toyota-DEMO.pdf",
        size: 4000,
      }),
    ),
  );
  await page.goto("/toyota/import");
  await expect(page.getByRole("alert")).toContainText(
    "Alege din nou PDF-ul de test",
  );
  await expect(page.getByText(example)).toBeEnabled();
  expect(
    await page.evaluate(() => sessionStorage.getItem("toyota.demo")),
  ).toBeNull();
});
