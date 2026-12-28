import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";

// Portul de probă servește aplicația privată din build cu transportul înlocuit.
const home = "http://127.0.0.1:8767/toyota/import#session=playwright-session";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const catalog = (page: Page) =>
  page.getByRole("region", { name: "Catalog local" });
const input = (page: Page, name: string) =>
  page.getByLabel(name, { exact: true });

async function read(page: Page, id: number) {
  const python =
    process.platform === "win32"
      ? ".venv\\Scripts\\python.exe"
      : ".venv/bin/python";
  const buffer = execFileSync(
    python,
    [
      "-B",
      "-c",
      [
        "from pypdf import PdfWriter",
        "from io import BytesIO",
        "import sys",
        "pdf = PdfWriter()",
        "for i in range(2): pdf.add_blank_page(width=420, height=470+i)",
        "pdf.add_metadata({'/Title':'catalog-test-" + id + "'})",
        "data = BytesIO()",
        "pdf.write(data)",
        "sys.stdout.buffer.write(data.getvalue())",
      ].join("\n"),
    ],
    { cwd: ".." },
  );
  await page.locator("input[type=file]").setInputFiles({
    name: "catalog-test.pdf",
    mimeType: "application/pdf",
    buffer,
  });
  await button(page, "Pagina 2").click();
  await page.getByRole("checkbox", { name: /Am dreptul/ }).check();
  await page.getByRole("button", { name: /Trimite la OpenAI/ }).click();
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
}

async function correct(
  page: Page,
  number: string,
  first: string,
  next: string,
) {
  await page.getByText("Corectează datele", { exact: true }).click();
  await input(page, "Companie").fill("LTM");
  await input(page, "Nr. de bord").fill(number);
  await input(page, "GEF(1)").fill(first);
  await input(page, "GEF(2)").fill(next);
  await button(page, "Salvează ciorna").click();
  await expect(button(page, "Acceptă orderul")).toBeVisible();
}

async function confirm(page: Page) {
  await button(page, "Acceptă orderul").click();
  await expect(page.locator(".summary")).toContainText("catalogul local");
  await expect(page.locator(".orderRow")).toContainText("GEF(2) · 0098");
  const submit = button(page, "Confirmă importul · 1 order");
  await expect(submit).toBeDisabled();
  await page.getByRole("checkbox", { name: /Am consultat/ }).check();
  await submit.click();
  await expect(page.getByText("Import local confirmat")).toBeVisible();
  await button(page, "Închide importul").click();
}

test("Catalog · învață din confirmare și aplică numai alegerea explicită, pe linie și rol", async ({
  page,
  request,
}) => {
  test.setTimeout(90000);
  const writes: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (req) => {
    if (["POST", "PUT"].includes(req.method()))
      writes.push(new URL(req.url()).pathname.split("/").at(-1)!);
  });
  await page.goto(home);
  const initial = page.waitForResponse((r) => r.url().endsWith("/catalog/0"));
  await read(page, 1);
  const response = await initial;
  expect(response.headers()["cache-control"]).toBe("no-store");
  expect((await request.get(response.url())).status()).toBe(403);
  await expect(catalog(page)).toContainText("DKV577");
  await expect(catalog(page)).toContainText("Fără potrivire");
  await expect(
    catalog(page).getByRole("button", { name: /Folosește/ }),
  ).toHaveCount(0);
  await correct(page, "8213", "T007", "0098");
  await expect(catalog(page)).toContainText(
    "Nou · se memorează la confirmarea importului",
  );
  await confirm(page);

  await read(page, 2);
  await expect(catalog(page)).toContainText("O potrivire");
  await expect(button(page, "Folosește LTM 8213")).toBeVisible();
  await expect(page.locator(".orderIdentity")).not.toContainText("8213");
  await expect(button(page, "Salvează ciorna")).toHaveCount(0);
  await correct(page, "8223", "T027", "0098");
  await expect(catalog(page)).toContainText("În catalog");
  await confirm(page);

  await read(page, 3);
  await expect(catalog(page)).toContainText("Mai multe potriviri");
  await expect(catalog(page)).toContainText("LTM 82?3");
  await expect(catalog(page)).toContainText("T0?7");
  await expect(catalog(page)).toContainText("0?98");
  await expect(button(page, "Folosește LTM 8213")).toBeVisible();
  await expect(button(page, "Folosește LTM 8223")).toBeVisible();
  await expect(button(page, "Folosește 0098")).toHaveCount(1);
  await expect(page.locator(".orderIdentity")).toContainText("Nespecificat");
  await page.screenshot({
    path: test.info().outputPath("catalog-desktop.png"),
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await catalog(page).scrollIntoViewIfNeeded();
  expect(
    await catalog(page).evaluate((el) => el.scrollWidth <= el.clientWidth),
  ).toBe(true);
  await page.screenshot({
    path: test.info().outputPath("catalog-telefon.png"),
  });
  const before = [...writes];
  await button(page, "Folosește 0098").click();
  await button(page, "Folosește LTM 8223").click();
  await expect(catalog(page)).toContainText("Modificat în ciornă");
  expect(writes).toEqual(before);
  const update = page.waitForResponse((r) => r.url().endsWith("/draft"));
  await button(page, "Salvează ciorna").click();
  const job = await (await update).json();
  const order = job.draft.orders[0];
  expect(order.truck).toBe("LTM 8223");
  expect(order.header_codes[1].reading).toBeNull();
  expect(order.header_codes[2].reading).toBe("0098");
  expect(order.trailer).toBeNull();
  expect(order.decision).toBe("pending");
  expect(job.extraction.orders[0].truck.raw).toBe("LTM 82?3");
  expect(job.extraction.orders[0].header_codes[2].reading.raw).toBe("0?98");
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
  await expect(button(page, "Folosește T007")).toBeVisible();
  await expect(button(page, "Folosește T027")).toBeVisible();
  await button(page, "Editează GEF(1) în ciornă").click();
  await expect(input(page, "GEF(1)")).toBeFocused();
  await input(page, "GEF(1)").fill("T017");
  await button(page, "Salvează ciorna").click();
  await input(page, "Alege manual · GEF(1)").selectOption("T007");
  const manual = page.waitForResponse((r) => r.url().endsWith("/draft"));
  await button(page, "Salvează ciorna").click();
  const corrected = await (await manual).json();
  expect(corrected.draft.orders[0].trailer).toBe("T007");
  expect(corrected.draft.orders[0].header_codes[2].reading).toBe("0098");
  expect(corrected.extraction.orders[0].header_codes[1].reading.raw).toBe(
    "T0?7",
  );
  await expect(button(page, "Acceptă orderul")).toBeVisible();
  await page.getByText("Corectează datele", { exact: true }).click();
  await input(page, "Linie").fill("DKV5 78");
  await expect(button(page, "Folosește T007")).toHaveCount(0);
  await button(page, "Salvează ciorna").click();
  await expect(catalog(page)).toContainText("DKV578");
  await expect(catalog(page)).toContainText("Apare pe altă linie");
  await expect(catalog(page)).not.toContainText("T027");
  expect(writes.filter((v) => v === "recognize")).toHaveLength(3);
  expect(writes.filter((v) => v === "confirm")).toHaveLength(2);
  expect(errors).toEqual([]);
});

test("Catalog · la eroare sau revizie depășită păstrează verificarea manuală", async ({
  page,
}) => {
  await page.goto(home);
  let attempts = 0;
  await page.route("**/catalog/0", async (route) => {
    attempts++;
    if (attempts === 1)
      return route.fulfill({
        status: 503,
        json: { code: "STORAGE_UNAVAILABLE", message: "Test", issues: [] },
      });
    if (attempts === 2) {
      const response = await route.fetch();
      return route.fulfill({
        response,
        json: { ...(await response.json()), revision: 99 },
      });
    }
    return route.continue();
  });
  await read(page, 4);
  await expect(
    page.getByText(/Catalogul local nu este disponibil/),
  ).toBeVisible();
  await expect(button(page, "Acceptă orderul")).toBeEnabled();
  await button(page, "Reîncearcă").click();
  await expect.poll(() => attempts).toBe(2);
  await expect(catalog(page)).toHaveCount(0);
  await button(page, "Reîncearcă").click();
  await expect(catalog(page)).toContainText("DKV577");
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
});
