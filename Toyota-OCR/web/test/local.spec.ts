import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";

test.skip(process.platform !== "win32", "Necesită Windows OCR");
test.setTimeout(90000);

async function start(page: Page, blank = false) {
  const buffer = execFileSync("../.venv/Scripts/python.exe", [
    "-B",
    "../sample_scan.py",
    "--stdout",
    ...(blank ? ["--blank"] : []),
  ]);
  await page.goto("/toyota/import");
  await page.getByRole("button", { name: "OCR local" }).click();
  await expect(page.getByText("Folosește PDF-ul de test")).toHaveCount(0);
  const input = page.locator("input[type=file]");
  await input.setInputFiles({
    name: "fals.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-invalid"),
  });
  await expect(page.getByRole("alert")).toContainText("deteriorat");
  await input.setInputFiles({
    name: "scan.pdf",
    mimeType: "application/pdf",
    buffer,
  });
  await page.getByText("Începe recunoașterea").click();
  await expect(
    page.getByText("Verifică orderele", { exact: true }),
  ).toBeVisible({
    timeout: 40000,
  });
  await expect(page.locator(".pendingPages")).toContainText(
    blank ? "· 1" : "· 2",
  );
  await page.getByText("Verifică orderele", { exact: true }).click();
  page.on("dialog", (dialog) => dialog.accept());
}

test("Windows OCR · scanare nouă, Check, pagină neatribuită, salvare și confirmare locală", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await start(page);
  await expect(page.locator("canvas")).toBeVisible();
  await expect(page.locator(".sheet")).toContainText("Check · Fără oră");
  await expect(page.getByLabel("Nr. de bord", { exact: true })).toHaveValue(
    "112",
  );
  await expect(page.getByLabel("Linie", { exact: true })).toHaveValue("DKV509");
  await expect(page.getByLabel("GEF", { exact: true })).toHaveValue("0071");
  await page.getByText("Text citit", { exact: false }).click();
  await expect(page.locator("pre")).toContainText("Zagruzka");
  await page.getByLabel("Pagina neatribuită 2").click();
  await page.getByText("Adaugă la orderul 1").click();
  await expect(page.getByText("Pagini neatribuite · 0")).toBeVisible();
  await page.getByRole("button", { name: "Include", exact: true }).click();
  await page.getByText("Salvează ciorna").click();
  await expect(page.getByText(/Ciornă salvată/)).toBeVisible();
  await page.reload();
  await page.getByText("Verifică orderele", { exact: true }).click();
  await expect(page.locator(".sheet")).toContainText("Pag. 1, 2");
  await page.getByText("Am verificat orderul").click();
  await page.getByText("Rezumat", { exact: true }).click();
  await page.getByRole("checkbox").check();
  await page.getByText("Confirmă importul · 1 order").click();
  await expect(page.getByText("Import local confirmat")).toBeVisible();
  await expect(page.locator(".receipt code")).toContainText("local-");
});

test("Windows OCR · fără ordere, completare manuală pe mobil", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await start(page, true);
  await expect(page.getByText(/Nu am identificat ordere/)).toBeVisible();
  await page.getByText("Vezi pagina").click();
  await expect(page.locator("canvas")).toBeVisible();
  await page.getByRole("button", { name: "Date", exact: true }).click();
  await page.getByText("Order nou pe pag. 1").click();
  await page.getByLabel("Linie", { exact: true }).fill("CAP007");
  await page.getByText("Salvează ciorna").click();
  await expect(page.getByText(/Ciornă salvată/)).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.reload();
  await page.getByText("Verifică orderele", { exact: true }).click();
  await expect(page.getByLabel("Linie", { exact: true })).toHaveValue("CAP007");
});

test("Windows OCR · eșecul motorului permite doar reluare explicită", async ({
  page,
}) => {
  const job = {
    id: "local-error",
    revision: 3,
    status: "failed",
    mode: "local_review",
    page_count: 1,
    error_code: "OCR_LANGUAGE",
  };
  let attempts = 0;
  await page.route("**/imports?mode=local_review", (r) =>
    r.fulfill({ json: job }),
  );
  await page.route("**/imports/local-error", (r) => r.fulfill({ json: job }));
  await page.route("**/imports/local-error/recognize", (r) => {
    attempts++;
    expect(r.request().postDataJSON()).toEqual({
      revision: 3,
      approve_external: false,
    });
    return r.fulfill({
      json: { ...job, revision: 5, error_code: "OCR_TIMEOUT" },
    });
  });
  await page.goto("/toyota/import");
  await page.getByRole("button", { name: "OCR local" }).click();
  await page
    .locator("input[type=file]")
    .setInputFiles("../examples/Toyota-DEMO.pdf");
  await expect(page.getByRole("alert")).toContainText(
    "Instalează componenta OCR",
  );
  await page.reload();
  await expect(page.getByRole("alert")).toContainText(
    "Instalează componenta OCR",
  );
  expect(attempts).toBe(0);
  await page.getByText("Reîncearcă OCR").click();
  await expect(page.getByRole("alert")).toContainText("timpul disponibil");
  expect(attempts).toBe(1);
});
