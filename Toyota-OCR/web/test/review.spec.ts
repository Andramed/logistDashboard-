import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import type { Job } from "../src/api/contract";
async function open(page: Page, fixture?: Job) {
  if (fixture)
    await page.route("**/imports", (route) => route.fulfill({ json: fixture }));
  await page.goto("/toyota/import");
  await page.getByText("Folosește PDF-ul de test").click();
  await page
    .locator("button.primary")
    .filter({ hasText: /Începe recunoașterea|Verifică fișele/ })
    .first()
    .waitFor();
  if (await page.getByText("Începe recunoașterea").isVisible())
    await page.getByText("Începe recunoașterea").click();
  await page.getByText("Verifică fișele", { exact: true }).click();
  await expect(page.getByLabel("Nr. de bord", { exact: true })).toBeVisible();
}
test("salvare și redeschidere, original, verificare și conflict", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await open(page);
  await expect(page.locator("canvas")).toBeVisible();
  await page.getByText("Am verificat fișa").click();
  const fleet = page.getByLabel("Nr. de bord", { exact: true });
  await fleet.fill("007");
  await expect(page.getByText("Am verificat fișa")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  await page.getByRole("button", { name: "Include", exact: true }).click();
  await page.getByText("Salvează ciorna").click();
  await expect(page.getByText(/Ciornă salvată/)).toBeVisible();
  await page.reload();
  await page.getByText("Verifică fișele", { exact: true }).click();
  await expect(fleet).toHaveValue("007");
  await expect(page.getByText("Camion citit · DEMO-T01")).toBeVisible();
  await fleet.fill("003");
  await page.route("**/draft", (r) =>
    r.fulfill({
      status: 409,
      json: { code: "STALE_REVISION", message: "Conflict", issues: [] },
    }),
  );
  await page.getByText("Salvează ciorna").click();
  await expect(page.locator("pre")).toContainText("DEMO-003");
  await expect(page.locator("pre")).toContainText("DEMO-007");
  await expect(fleet).toHaveValue("003");
});
test("Toyota · Check, GEF 2 și navigare mobilă", async ({ page }) => {
  const j: Job = JSON.parse(
    readFileSync("../examples/toyota-review.json", "utf8"),
  );
  const i = j.operations.findIndex((o) =>
    o.stages.some((s) => s.task === "check"),
  );
  j.draft!.orders[i].decision = "include";
  const op = j.operations[3];
  op.current_trailer = null;
  op.trailers[0].number = null;
  j.draft!.orders[3].header_codes.find((c) => c.label === "GEF(1)")!.reading =
    null;
  await open(page, j);
  await expect(page.locator(".sheet").nth(3)).toContainText(
    "Nespecificată → T05",
  );
  await expect(page.locator(".sheet").nth(i)).toContainText("Check · Fără oră");
  await page.locator(".sheet").nth(i).click();
  await page.setViewportSize({ width: 390, height: 844 });
  const fleet = page.getByLabel("Nr. de bord", { exact: true });
  await fleet.focus();
  await page.getByRole("button", { name: "Original" }).click();
  await page.getByRole("button", { name: "Date", exact: true }).click();
  await expect(fleet).toBeFocused();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
});
test("structură, decizii și anularea programului de jos", async ({ page }) => {
  page.setDefaultTimeout(5000);
  await open(page);
  page.on("dialog", (d) => d.accept());
  const save = async () => {
    await page.getByText("Salvează ciorna").click();
    await expect(page.getByText(/Ciornă salvată/)).toBeVisible();
  };
  await page.getByText("+ Adaugă notă din colț").click();
  await page.getByLabel("Nota 1", { exact: true }).fill("Check");
  await page.getByLabel("Acțiune", { exact: true }).selectOption("check");
  await page.getByRole("button", { name: "Include", exact: true }).click();
  await save();
  await expect(
    page.getByText("Anulate prin nota din colț", { exact: false }),
  ).toBeVisible();
  await expect(page.locator(".sheet").first()).toContainText(
    "Check · Fără oră",
  );
  await page.getByLabel("Zonă", { exact: true }).selectOption("body");
  await expect(page.getByText(/Programul de jos revine/)).toBeVisible();
  await save();
  await expect(
    page.getByText("Program de verificat", { exact: true }),
  ).toBeVisible();
  await page.getByText("Am verificat fișa").click();
  await page.getByText(/Organizează fișele/).click();
  await page.getByRole("button", { name: "Jos", exact: true }).click();
  await expect(page.getByText(/0 verificate/)).toBeVisible();
  await save();
  await page.reload();
  await page.getByText("Verifică fișele", { exact: true }).click();
  await expect(page.getByText("Camion citit · DEMO-T02")).toBeVisible();
  await page.getByRole("button", { name: "Exclude", exact: true }).click();
  await page.getByLabel("Filtrează fișele").selectOption("exclude");
  await expect(page.locator(".sheet")).toHaveCount(1);
  await page.getByText(/Organizează fișele/).click();
  await page.getByRole("button", { name: "Separă" }).click();
  await expect(page.locator(".sheet")).toHaveCount(3);
  await page.locator(".sheet").first().click();
  await page.getByRole("button", { name: "Reunește" }).click();
  await expect(page.locator(".sheet")).toHaveCount(2);
});
