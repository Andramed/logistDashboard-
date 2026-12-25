import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";

// Portul 8767 folosește bundle-ul de producție și înlocuiește strict transportul OpenAI.
const origin = "http://127.0.0.1:8767";
const home = origin + "/toyota/import";
const base = origin + "/api/v1/toyota";
const session = { "X-Toyota-Session": "playwright-session" };
const button = (page: Page, name: string | RegExp) =>
  page.getByRole("button", { name, exact: typeof name === "string" });
const consent = (page: Page) =>
  page.getByRole("checkbox", { name: /Am dreptul/ });
const send = (page: Page) => button(page, /Trimite la OpenAI/);
const correct = (page: Page) =>
  page.getByText("Corectează datele", { exact: true }).click();
const acceptOrder = (page: Page) => button(page, "Acceptă orderul");

function pdf(n: number) {
  const python =
    process.platform === "win32"
      ? ".venv\\Scripts\\python.exe"
      : ".venv/bin/python";
  return execFileSync(
    python,
    [
      "-B",
      "-c",
      "from test_openai_orders import document; import sys; sys.stdout.buffer.write(document(" +
        n +
        "))",
    ],
    { cwd: ".." },
  );
}
async function start(page: Page) {
  await page.goto(home + "#session=playwright-session");
  await expect(button(page, "OpenAI")).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(home);
  await expect(page.getByText("Folosește PDF-ul de test")).toHaveCount(0);
}
async function upload(page: Page, n: number) {
  await page.locator("input[type=file]").setInputFiles({
    name: "ordere-test.pdf",
    mimeType: "application/pdf",
    buffer: pdf(n),
  });
}

test("OpenAI · sesiunea protejează documentele, profilul și recunoașterea", async ({
  request,
  page,
}) => {
  const locked = await request.get(base + "/settings");
  expect(locked.status()).toBe(403);
  expect((await locked.json()).code).toBe("SESSION_REQUIRED");
  const info = await request.get(base + "/settings", { headers: session });
  expect(info.headers()["cache-control"]).toBe("no-store");
  expect((await info.json()).openai_configured).toBe(true);
  expect(await info.text()).not.toContain("browser-fixture");
  const bad = await request.post(base + "/openai/check", {
    headers: { ...session, Origin: "https://example.org" },
  });
  expect(bad.status()).toBe(403);
  for (const path of [
    "/.env",
    "/data/imports.sqlite3",
    "/api/v1/toyota/imports/unknown/source",
  ]) {
    expect((await request.get(origin + path)).ok()).toBe(false);
  }
  const response = await request.post(base + "/imports?mode=private", {
    headers: { ...session, "Content-Type": "application/pdf" },
    data: pdf(3),
  });
  const job = await response.json();
  expect(job.status).toBe("uploaded");
  const id = base + "/imports/" + job.id;
  for (const path of ["", "/source", "/preview/1", "/plan"]) {
    expect((await request.get(id + path)).status()).toBe(403);
  }
  expect(
    (await request.get(id + "/preview/4", { headers: session })).status(),
  ).toBe(422);
  const data = { revision: job.revision, pages: [1], approve_external: false };
  expect((await request.post(id + "/recognize", { data })).status()).toBe(403);
  const unapproved = await request.post(id + "/recognize", {
    data,
    headers: session,
  });
  expect(unapproved.status()).toBe(422);
  expect((await unapproved.json()).code).toBe("APPROVAL_REQUIRED");
  await page.goto(home);
  await expect(page.getByRole("alert")).toContainText("PORNESTE-OPENAI.bat");
  await expect(button(page, "Alege PDF")).toBeDisabled();
});

test("OpenAI · verificare, previzualizare, consimțământ, corecție și încă un order", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 940 });
  const posts: string[] = [];
  const other: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (req) => {
    if (
      !req.url().startsWith(origin) &&
      !req.url().startsWith("blob:") &&
      !req.url().startsWith("data:")
    )
      other.push(req.url());
    if (req.method() === "POST")
      posts.push(new URL(req.url()).pathname.split("/").at(-1)!);
  });
  await start(page);
  await expect(page.getByText("Cheie detectată local")).toBeVisible();
  await page.screenshot({
    path: test.info().outputPath("openai-inceput.png"),
    fullPage: true,
  });
  await button(page, "Verifică accesul").click();
  await expect(page.getByText("Acces la model verificat")).toBeVisible();
  const model = page.getByRole("combobox", { name: "Model OpenAI" });
  await expect(model).toHaveValue("gpt-5.4-2026-03-05");
  await expect(model.locator("option")).toHaveText([
    "GPT-5.4",
    "GPT-6.3 Astra",
    "GPT-6.2 Sol",
  ]);
  await model.selectOption("gpt-6.2-sol");
  await upload(page, 5);
  await expect(model).toHaveValue("gpt-6.2-sol");
  await consent(page).check();
  await model.selectOption("gpt-6.3-astra");
  await expect(consent(page)).not.toBeChecked();
  await expect(button(page, "Pagina 1")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(send(page)).toBeDisabled();
  await consent(page).check();
  await button(page, "Pagina 3").click();
  await expect(consent(page)).not.toBeChecked();
  await button(page, "Pagina 1").click();
  await button(page, "Vezi imaginile").click();
  const preview = page.getByRole("img", { name: /Imaginea paginii 3/ });
  await expect(preview).toBeVisible();
  await expect
    .poll(() =>
      preview.evaluate((img) => (img as HTMLImageElement).naturalWidth),
    )
    .toBeGreaterThan(1000);
  await button(page, "Închide previzualizarea").click();
  await expect(send(page)).toBeDisabled();
  await page.screenshot({
    path: test.info().outputPath("openai-pagini.png"),
    fullPage: true,
  });
  expect(posts).toEqual(["check", "imports"]);
  await consent(page).check();
  const submitted = page.waitForResponse((r) => r.url().endsWith("/recognize"));
  await send(page).evaluate((b) => {
    (b as HTMLButtonElement).click();
    (b as HTMLButtonElement).click();
  });
  const post = await submitted;
  expect(post.status()).toBe(202);
  expect(post.request().postDataJSON()).toEqual({
    revision: 1,
    pages: [3],
    model: "gpt-6.3-astra",
    approve_external: true,
  });
  await page.reload();
  const review = button(page, "Verifică orderele");
  await expect(review).toBeVisible();
  expect(posts).toEqual(["check", "imports", "recognize"]);
  await expect(page.getByText("Consum raportat de OpenAI")).toBeVisible();
  await expect(
    page.getByText(/Pagini analizate de OpenAI · 1 din 5/),
  ).toBeVisible();
  await expect(page.locator("article")).toContainText("Доставка ETA 00³⁰");
  await expect(page.locator("article")).toContainText("ETA 00:30");
  await review.click();
  await expect(page.locator("canvas")).toBeVisible();
  const fleet = page.getByLabel("Nr. de bord", { exact: true });
  await expect(fleet).toBeHidden();
  await expect(page.locator(".orderIdentity")).toContainText("LTM9000");
  const stage = page.getByRole("group", { name: "Sarcina DKV" });
  await expect(stage).toContainText("DKV509");
  await expect(stage).toContainText("Dostavka");
  await expect(stage).toContainText("TMMF");
  await expect(stage).toContainText("ETA 00:30");
  await expect(stage).toContainText("Sus în stânga");
  await expect(stage).not.toContainText("23:40");
  await expect(
    stage.getByRole("button", { name: "Vezi originalul · pag. 3" }),
  ).toBeVisible();
  await correct(page);
  await expect(fleet).toHaveValue("9000");
  await expect(
    page.getByText("Original · Доставка ETA 00³⁰", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByLabel("Ora de sosire la TMMF", { exact: true }),
  ).toHaveValue("00:30");
  await correct(page);
  await page.screenshot({
    path: test.info().outputPath("dkv-livrare.png"),
    fullPage: true,
  });
  const readings = page.locator(".initialReadings");
  await readings.locator("summary").click();
  await expect(readings).toContainText("Доставка ETA 00³⁰");
  await expect(readings).toContainText("Interpretat 00:30");
  await expect(readings).toContainText("Scris de mână");
  await readings.locator("summary").click();
  await correct(page);
  await fleet.fill("007");
  await expect(page.locator(".evidence")).toContainText("Nr. de bord");
  await button(page, "Salvează ciorna").click();
  await expect(page.getByText(/Ciornă salvată/)).toBeVisible();
  await acceptOrder(page).click();
  await expect(page.locator(".decisionTag")).toHaveText("Acceptat");
  await button(page, /Analizează alte pagini/).click();
  await expect(consent(page)).not.toBeChecked();
  await expect(button(page, "Pagina 3")).toHaveCount(0);
  await expect(model).toHaveValue("gpt-6.3-astra");
  await expect(page.locator(".aiUsage")).toContainText("gpt-6.3-astra");
  await model.selectOption("gpt-5.4-2026-03-05");
  await expect(consent(page)).not.toBeChecked();
  await consent(page).check();
  await send(page).click();
  await expect(page.locator(".orderKicker")).toContainText("Orderul 2");
  await expect(page.locator(".reviewProgress")).toContainText("1 din 2");
  await button(page, "Import").click();
  await expect(
    page.getByText(/Pagini analizate de OpenAI · 2 din 5/),
  ).toBeVisible();
  await expect(page.locator("article")).toHaveCount(2);
  await expect(page.locator(".aiUsage")).toContainText("gpt-5.4-2026-03-05");
  await review.click();
  await expect(page.locator(".orderKicker")).toContainText("Orderul 2");
  await page.locator(".sheet").first().click();
  await correct(page);
  await expect(fleet).toHaveValue("007");
  await readings.locator("summary").click();
  await expect(readings).toContainText("LTM 9000");
  await readings.locator("summary").click();
  await expect(page.locator(".sheet")).toHaveCount(2);
  await button(page, "Rezumat").click();
  await expect(
    page.getByText(/După confirmare nu mai poți adăuga/),
  ).toBeVisible();
  await expect(button(page, /Confirmă importul/)).toBeDisabled();
  expect(posts).toEqual(["check", "imports", "recognize", "recognize"]);
  expect(other).toEqual([]);
  expect(errors).toEqual([]);
});

test("OpenAI · telefon, trei pagini, limită API, reîncărcare fără retrimitere", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  let posts = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/recognize")) posts++;
  });
  await start(page);
  await upload(page, 4);
  await button(page, "Pagina 2").click();
  await button(page, "Pagina 4").click();
  await expect(button(page, "Pagina 3")).toBeDisabled();
  await expect(send(page)).toHaveText(/3 pagini/);
  await consent(page).check();
  await page.screenshot({
    path: test.info().outputPath("openai-mobil.png"),
    fullPage: true,
  });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await send(page).click();
  await expect(page.getByRole("alert")).toContainText("Limită OpenAI atinsă");
  await expect(page.getByText(/nu am reluat automat/i)).toBeVisible();
  await page.reload();
  await expect(page.getByRole("alert")).toContainText("Limită OpenAI atinsă");
  await expect(send(page)).toBeDisabled();
  await expect(consent(page)).not.toBeChecked();
  expect(await page.content()).not.toContain("not-for-ui");
  expect(posts).toBe(1);
});

test("OpenAI · lipsa cheii, acces refuzat și buget indisponibil", async ({
  page,
}) => {
  await page.route("**/toyota/settings", async (r) => {
    const data = await r.fetch();
    await r.fulfill({
      response: data,
      json: { ...(await data.json()), openai_configured: false },
    });
  });
  await start(page);
  await expect(page.getByRole("alert")).toContainText("Cheia OpenAI lipsește");
  await expect(button(page, "Verifică accesul")).toHaveCount(0);
  await upload(page, 2);
  await expect(consent(page)).toBeDisabled();
  await expect(send(page)).toBeDisabled();
  await page.unroute("**/toyota/settings");
  await page.route("**/openai/check", (r) =>
    r.fulfill({
      status: 503,
      json: { code: "OPENAI_HTTP_401", message: "test", issues: [] },
    }),
  );
  await page.route("**/toyota/budget", (r) => r.abort());
  await start(page);
  await button(page, "Verifică accesul").click();
  await expect(page.getByRole("alert")).toContainText(
    "OpenAI nu a acceptat cheia",
  );
  await upload(page, 2);
  await expect(
    page.getByRole("alert").filter({ hasText: "Buget indisponibil" }),
  ).toBeVisible();
  await expect(send(page)).toBeDisabled();
});

test("OpenAI · modele diferite în proiect, alegere explicită la pierderea accesului", async ({
  page,
}) => {
  await start(page);
  let models = ["gpt-5.4-2026-03-05"];
  await page.route("**/openai/check", (r) =>
    r.fulfill({ json: { models, model: models[0] } }),
  );
  const model = page.getByRole("combobox", { name: "Model OpenAI" });
  await button(page, "Verifică accesul").click();
  await expect(page.getByText(/nicio variantă GPT-6/)).toBeVisible();
  await expect(model.locator("option")).toHaveCount(1);
  models = ["gpt-6.2-sol"];
  await button(page, "Verifică accesul").click();
  await expect(model).toHaveValue("");
  await model.selectOption("gpt-6.2-sol");
  models = ["gpt-5.4-2026-03-05"];
  await button(page, "Verifică accesul").click();
  await expect(model).toHaveValue("");
  await expect(model.locator("option")).toHaveText([
    "Alege modelul",
    "GPT-5.4",
  ]);
});

test("OpenAI · verificare și confirmare locală explicită, fără o nouă analiză", async ({
  page,
}) => {
  await start(page);
  await upload(page, 1);
  await consent(page).check();
  await send(page).click();
  await expect(acceptOrder(page)).toBeInViewport();
  await expect(button(page, "Am verificat orderul")).toHaveCount(0);
  await expect(button(page, "Salvează ciorna")).toHaveCount(0);
  await acceptOrder(page).click();
  await expect(
    page.getByRole("heading", { name: "Rezumat import Toyota" }),
  ).toBeVisible();
  await expect(page.getByText(/Decizii verificate · 1 din 1/)).toBeVisible();
  await expect(page.locator(".orderRow")).toContainText("Acceptat");
  const sources = button(page, /Orderul 1 · \d+ citiri de verificat/);
  await expect(sources).toHaveCount(1);
  await sources.click();
  await expect(page.locator(".initialReading").first()).toBeVisible();
  await button(page, "Rezumat").click();
  const confirm = button(page, "Confirmă importul · 1 order");
  await expect(confirm).toBeDisabled();
  await page.getByRole("checkbox", { name: /Am consultat/ }).check();
  await confirm.click();
  await expect(page.getByText("Import local confirmat")).toBeVisible();
  const id = await page.locator(".receipt code").textContent();
  await button(page, "Închide importul").click();
  await upload(page, 1);
  await expect(page.locator(".receipt code")).toHaveText(id!);
  await expect(send(page)).toHaveCount(0);
});

test("OpenAI · DKV1, 23 de pagini, prima încărcare și corectarea orei", async ({
  page,
}) => {
  await page.setViewportSize({ width: 981, height: 735 });
  let requests = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/recognize")) requests++;
  });
  await start(page);
  await button(page, "Verifică accesul").click();
  await page
    .getByRole("combobox", { name: "Model OpenAI" })
    .selectOption("gpt-6.2-sol");
  await upload(page, 23);
  await consent(page).check();
  await send(page).click();
  const result = page.getByRole("group", { name: "Sarcina DKV" });
  await expect(result).toContainText("DKV103");
  await expect(result).toContainText("Zagruzka");
  await expect(result).toContainText("Depozit Nord");
  await expect(result).toContainText("23:30");
  await expect(result).not.toContainText(
    "Orele din programul de jos sunt anulate",
  );
  await expect(acceptOrder(page)).toBeInViewport();
  await expect(page.locator(".scan canvas")).toBeInViewport();
  await expect(result).toBeInViewport();
  await expect(result).not.toContainText("01:00");
  const tools = page.getByText("Organizează paginile · 22 neatribuite");
  await expect(tools).toBeVisible();
  await expect(button(page, "Pagina neatribuită 2")).toBeHidden();
  await page.screenshot({
    path: test.info().outputPath("dkv-prima-incarcare.png"),
    fullPage: true,
  });
  await button(page, "Vezi originalul · pag. 1").click();
  await expect(page.locator(".scan canvas")).toBeVisible();
  await expect(result).toBeVisible();
  await tools.click();
  await expect(button(page, "Pagina neatribuită 2")).toBeVisible();
  await tools.click();
  await result.locator("summary").click();
  await expect(result.getByText(/Schimb șofer/)).toBeVisible();
  await result.locator("summary").click();
  await acceptOrder(page).click();
  await expect(page.locator(".decisionTag")).toHaveText("Acceptat");
  await correct(page);
  const arrival = page.getByLabel("Ora primei încărcări", { exact: true });
  await expect(arrival).toHaveValue("23:30");
  await expect(
    page.getByLabel("Locul primei încărcări", { exact: true }),
  ).toHaveValue("Depozit Nord");
  await arrival.fill("");
  await button(page, "Salvează ciorna").click();
  await expect(result).toContainText("Fără oră");
  await expect(result).toContainText("Verifică prima încărcare");
  await expect(
    page.getByText(/Verifică ora scrisă cu pixul la prima încărcare/),
  ).toBeVisible();
  await correct(page);
  await arrival.fill("23:45");
  await button(page, "Salvează ciorna").click();
  await expect(result).toContainText("23:45");
  const readings = page.locator(".initialReadings");
  await readings.locator("summary").click();
  await expect(readings).toContainText("23³⁰");
  await expect(readings).not.toContainText("23:45");
  await page.reload();
  await button(page, "Verifică orderele").click();
  await expect(result).toContainText("23:45");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(result).toBeInViewport();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.screenshot({
    path: test.info().outputPath("dkv-telefon.png"),
    fullPage: true,
  });
  expect(requests).toBe(1);
});

test("OpenAI · DKV pe două pagini, ora tipărită rămâne inactivă", async ({
  page,
}) => {
  await start(page);
  await button(page, "Verifică accesul").click();
  await page
    .getByRole("combobox", { name: "Model OpenAI" })
    .selectOption("gpt-6.2-sol");
  await upload(page, 7);
  await button(page, "Pagina 6").click();
  await consent(page).check();
  await send(page).click();
  const result = page.getByRole("group", { name: "Sarcina DKV" });
  await expect(result).toContainText("Depozit Nord");
  await expect(result).toContainText("Fără oră");
  await expect(result).not.toContainText("23:30");
  await button(page, "Vezi originalul · pag. 6").click();
  await expect(page.locator(".scan .tools")).toContainText("6 / 7");
  await correct(page);
  const arrival = page.getByLabel("Ora primei încărcări", { exact: true });
  await expect(arrival).toHaveValue("");
  await page
    .getByLabel("Locul primei încărcări", { exact: true })
    .fill("Depozit Nord A");
  await button(page, "Salvează ciorna").click();
  await expect(result).toContainText("Depozit Nord A");
  await expect(result).toContainText("Fără oră");
  await correct(page);
  await arrival.fill("00:15");
  await button(page, "Salvează ciorna").click();
  await expect(result).toContainText("Sosire 00:15");
  await expect(result).not.toContainText("23:30");
});

test("Verificare rapidă · o eroare de salvare nu validează, iar dublul clic decide o singură dată", async ({
  page,
}) => {
  await page.setViewportSize({ width: 981, height: 735 });
  let saves = 0,
    confirms = 0,
    recognitions = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/recognize")) recognitions++;
    if (r.url().endsWith("/confirm")) confirms++;
  });
  await page.route("**/draft", async (route) => {
    saves++;
    if (saves === 1)
      await route.fulfill({
        status: 503,
        json: { code: "OFFLINE", message: "Salvare întreruptă.", issues: [] },
      });
    else await route.continue();
  });
  await start(page);
  await upload(page, 8);
  await consent(page).check();
  await send(page).click();
  await acceptOrder(page).click();
  await expect(page.getByRole("status")).toContainText("Salvare întreruptă.");
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
  await expect(acceptOrder(page)).toBeEnabled();
  await acceptOrder(page).evaluate((el) => {
    (el as HTMLButtonElement).click();
    (el as HTMLButtonElement).click();
  });
  await expect(page.locator(".decisionTag")).toHaveText("Acceptat");
  expect(saves).toBe(2);
  await button(page, "Schimbă decizia").click();
  await button(page, "Ignoră orderul").click();
  await expect(page.locator(".decisionTag")).toHaveText("Ignorat");
  await button(page, "Rezumat").click();
  await expect(button(page, /Confirmă importul/)).toBeDisabled();
  await expect(page.getByText("Acceptă cel puțin un order.")).toBeVisible();
  expect(saves).toBe(3);
  expect(confirms).toBe(0);
  expect(recognitions).toBe(1);
});

test("Verificare rapidă · două ordere, amânare, revenire și acceptare fără retrimitere", async ({
  page,
}) => {
  await page.setViewportSize({ width: 981, height: 735 });
  const decisions: string[][] = [];
  let recognitions = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/recognize")) recognitions++;
    if (r.url().endsWith("/draft"))
      decisions.push(
        r
          .postDataJSON()
          .draft.orders.map((o: { decision: string }) => o.decision),
      );
  });
  await start(page);
  await upload(page, 9);
  await consent(page).check();
  await send(page).click();
  await acceptOrder(page).click();
  await button(page, /Analizează alte pagini/).click();
  await expect(consent(page)).not.toBeChecked();
  await consent(page).check();
  await send(page).click();
  const order = page.locator(".orderKicker");
  await expect(order).toContainText("Orderul 2");
  const select = page.getByRole("combobox", { name: "Alege orderul" });
  await select.selectOption("0");
  await button(page, "Schimbă decizia").click();
  await button(page, "Necesită verificare").click();
  await expect(order).toContainText("Orderul 2");
  await expect(page.locator(".reviewProgress")).toContainText("0 din 2");
  await expect(page.locator(".scan .tools")).toContainText("2 / 9");
  await button(page, "Revino").click();
  await expect(order).toContainText("Orderul 1");
  await expect(order).toContainText("De verificat");
  await expect(page.locator(".scan .tools")).toContainText("1 / 9");
  await acceptOrder(page).click();
  await expect(order).toContainText("Orderul 2");
  await expect(page.locator(".reviewProgress")).toContainText("1 din 2");
  await acceptOrder(page).dispatchEvent("click", { detail: 2 });
  await expect(order).toContainText("De verificat");
  await button(page, "Ignoră orderul").click();
  await expect(page.locator(".reviewProgress")).toContainText("2 din 2");
  await expect(button(page, /Analizează alte pagini · 7/)).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await button(page, "Original").click();
  await expect(page.locator(".scan canvas")).toBeInViewport();
  await button(page, "Date").click();
  await expect(order).toBeInViewport();
  await button(page, "Rezumat").click();
  await expect(page.locator(".orderRow").nth(0)).toContainText("Acceptat");
  await expect(page.locator(".orderRow").nth(1)).toContainText("Ignorat");
  await expect(button(page, "Confirmă importul · 1 order")).toBeDisabled();
  expect(recognitions).toBe(2);
  expect(decisions).toEqual([
    ["include"],
    ["pending", "pending"],
    ["include", "pending"],
    ["include", "exclude"],
  ]);
});

test("Verificare rapidă · corectarea unei erori blocante și conflict de revizie", async ({
  page,
}) => {
  await start(page);
  await upload(page, 10);
  await consent(page).check();
  await send(page).click();
  await correct(page);
  const line = page.getByLabel("Linie", { exact: true });
  await line.fill("");
  await button(page, "Salvează ciorna").click();
  await acceptOrder(page).click();
  const fix = button(page, /Completează codul liniei/);
  await expect(fix).toBeVisible();
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
  await fix.click();
  await expect(line).toBeFocused();
  await line.fill("DKV5 09");
  await button(page, "Salvează ciorna").click();
  await expect(fix).toHaveCount(0);
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
  await page.route(
    "**/draft",
    (r) =>
      r.fulfill({
        status: 409,
        json: { code: "CONFLICT", message: "Conflict", issues: [] },
      }),
    { times: 1 },
  );
  await acceptOrder(page).click();
  await expect(page.getByRole("alert")).toContainText("Conflict de revizie");
  await expect(acceptOrder(page)).toBeDisabled();
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
  page.once("dialog", (d) => d.accept());
  await button(page, "Încarcă versiunea serverului").click();
  await expect(acceptOrder(page)).toBeEnabled();
  await acceptOrder(page).click();
  await expect(page.locator(".decisionTag")).toHaveText("Acceptat");
  await page.reload();
  await button(page, "Verifică orderele").click();
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
  await expect(acceptOrder(page)).toBeEnabled();
});

test("Verificare rapidă · pagini fără ordere, completare manuală pe mobil", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await start(page);
  await upload(page, 11);
  // Simulează o pagină fără niciun order în răspunsul de recunoaștere.
  await page.route("**/imports/*", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const response = await route.fetch();
    const job = await response.json();
    if (job.status === "review") {
      job.draft.orders = [];
      job.draft.source_orders = [];
      job.draft.unassigned_pages = Array.from({ length: 11 }, (_, i) => i + 1);
      job.extraction.orders = [];
      job.operations = [];
      job.issues = [
        {
          level: "block",
          code: "NO_ORDERS",
          path: "/orders",
          message: "Adaugă un order.",
        },
      ];
    }
    return route.fulfill({ response, json: job });
  });
  await consent(page).check();
  await send(page).click();
  await button(page, "Verifică orderele").click();
  await expect(page.getByText(/Nu am identificat ordere/)).toBeVisible();
  await expect(button(page, "Rezumat")).toHaveCount(0);
  await expect(acceptOrder(page)).toHaveCount(0);
  await button(page, "Vezi pagina").click();
  await expect(page.locator("canvas")).toBeVisible();
  await button(page, "Date").click();
  page.once("dialog", (d) => d.accept());
  await button(page, "Order nou pe pag. 1").click();
  await correct(page);
  await page.getByLabel("Linie", { exact: true }).fill("CAP007");
  await expect(button(page, "Salvează ciorna")).toBeVisible();
  expect(errors).toEqual([]);
});
