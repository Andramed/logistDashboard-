import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";

// Server privat de probă, cu bază temporară și transport înlocuit înainte de pornire.
const home = "http://127.0.0.1:8769/toyota/import#session=playwright-session";
const headers = { "X-Toyota-Session": "playwright-session" };
const button = (page: Page, name: string | RegExp) =>
  page.getByRole("button", { name, exact: typeof name === "string" });
const row = (page: Page, n: number) =>
  page.getByRole("article", { name: "Orderul " + n, exact: true });
const check = (page: Page, n: number) => row(page, n).getByRole("checkbox");
const group = (page: Page, n: number) =>
  button(page, "Acceptă selecția · " + n);
const consent = (page: Page) =>
  page.getByRole("checkbox", { name: /Am dreptul/ });
const warning = (page: Page) =>
  page.getByRole("checkbox", { name: /Am consultat/ });
const send = (page: Page) => button(page, /Trimite la OpenAI/);
const progress = (page: Page) => page.locator(".reviewProgress");

async function read(page: Page, label: string, pages = 1, firstOnly = false) {
  await page.goto(home);
  const python =
    process.platform === "win32"
      ? ".venv\\Scripts\\python.exe"
      : ".venv/bin/python";
  const pdf = execFileSync(
    python,
    [
      "-B",
      "-c",
      "from test_openai_orders import document; import sys; sys.stdout.buffer.write(document(" +
        pages +
        "))",
    ],
    { cwd: ".." },
  );
  await page.locator("input[type=file]").setInputFiles({
    name: "grup-test.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.concat([pdf, Buffer.from("\n% synthetic-" + label + "\n")]),
  });
  if (pages === 2 && !firstOnly) await button(page, "Pagina 2").click();
  await consent(page).check();
  const preview = page.waitForResponse((r) =>
    r.url().endsWith("/compact-review"),
  );
  await send(page).click();
  await expect(page.locator(".review.compact")).toBeVisible();
  const response = await preview;
  return response.url().replace(/\/compact-review$/, "");
}

async function selectPair(page: Page) {
  await check(page, 1).check();
  await check(page, 2).check();
  await expect(group(page, 2)).toBeEnabled();
  await expect(button(page, "Rezumat")).toBeDisabled();
}

test("Listă · decizii mixte, avertismente, acces la PDF la cerere și editare după verificare", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 910 });
  const calls: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" || r.url().endsWith("/source"))
      calls.push(r.url().split("/").at(-1)!);
  });
  const id = await read(page, "mixt", 2);
  expect((await page.request.get(id + "/compact-review")).status()).toBe(403);
  expect(
    (await page.request.put(id + "/compact-review", { data: {} })).status(),
  ).toBe(403);
  await expect(page.locator(".compactRow")).toHaveCount(4);
  await expect(progress(page)).toContainText("0 din 4");
  await expect(page.locator(".scan")).toHaveCount(0);
  expect(calls).not.toContain("source");
  for (const text of [
    "DKV103",
    "LTM8101",
    "GEF 1",
    "0101",
    "GEF 2",
    "0201",
    "Dostavka",
    "Test B",
    "ETA 00:00",
    "Oră fără dată",
  ])
    await expect(row(page, 1)).toContainText(text);
  await expect(row(page, 1)).not.toContainText(/Colectare|03:15|23:40/);
  for (const text of ["DKV509", "Zagruzka", "Test A", "Test B", "23:40"])
    await expect(row(page, 2)).toContainText(text);
  await expect(row(page, 3)).toContainText("Citiri neclare");
  await expect(row(page, 3)).toContainText("LTM 81?3");
  await expect(row(page, 3)).toContainText("Livrare lipsă");
  await expect(row(page, 4)).toContainText("Blocaj");
  await expect(check(page, 3)).toBeDisabled();
  await expect(check(page, 4)).toBeDisabled();
  await expect(group(page, 0)).toBeDisabled();
  await check(page, 1).check();
  await page.screenshot({
    path: test.info().outputPath("compact-desktop.png"),
  });
  const filter = page.getByLabel("Filtrează lista");
  await filter.selectOption("issues");
  await expect(page.locator(".compactRow")).toHaveCount(2);
  await filter.selectOption("available");
  await expect(check(page, 1)).toBeChecked();
  await check(page, 2).check();
  await filter.selectOption("all");
  const write = page.waitForRequest(
    (r) => r.url().endsWith("/compact-review") && r.method() === "PUT",
  );
  await group(page, 2).evaluate((b: HTMLButtonElement) => {
    b.click();
    b.click();
  });
  const sent = (await write).postDataJSON();
  expect(Object.keys(sent).sort()).toEqual(["reviewed", "revision"]);
  expect(
    sent.reviewed.map((v: { order_index: number }) => v.order_index),
  ).toEqual([0, 1]);
  await expect(progress(page)).toContainText("2 din 4");
  await expect(row(page, 1)).toContainText("Acceptat");
  expect(calls.filter((v) => v === "compact-review")).toHaveLength(1);
  await button(page, "Rezumat").click();
  await expect(button(page, /Confirmă importul/)).toBeDisabled();
  await button(page, "Înapoi la listă").click();
  await button(page, "Detalii order 1").click();
  await expect(page.locator(".scan canvas")).toBeVisible();
  expect(calls).toContain("source");
  await page.locator(".corrections > summary").click();
  await page.getByLabel("Ora de sosire la TMMF", { exact: true }).fill("00:15");
  await expect(progress(page)).toContainText("1 din 4");
  await expect(button(page, "Listă compactă")).toBeDisabled();
  const saved = page.waitForResponse((r) => r.url().endsWith("/draft"));
  await button(page, "Salvează ciorna").click();
  const result = await (await saved).json();
  expect(result.extraction.orders[0].actions[0].time.value).toBe("00:00");
  await button(page, "Listă compactă").click();
  await expect(row(page, 1)).toContainText("ETA 00:15");
  await expect(check(page, 1)).not.toBeChecked();
  await expect(row(page, 2)).toContainText("Acceptat");
  await button(page, "Detalii order 3").click();
  await button(page, "Ignoră orderul").click();
  await expect(progress(page)).toContainText("2 din 4");
  await expect(row(page, 3)).toContainText("Ignorat");
  expect(calls.filter((v) => v === "recognize")).toHaveLength(1);
  expect(calls).not.toContain("confirm");
});

test("Listă · laptop, nicio selecție implicită și confirmare finală separată", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST") posts.push(r.url().split("/").at(-1)!);
  });
  await read(page, "laptop");
  await expect(check(page, 1)).not.toBeChecked();
  await expect(check(page, 2)).not.toBeChecked();
  await check(page, 2).check();
  await expect(group(page, 1)).toBeVisible();
  await page.screenshot({
    path: test.info().outputPath("compact-laptop.png"),
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  await check(page, 1).check();
  await group(page, 2).click();
  const confirm = button(page, "Confirmă importul · 2 ordere");
  await expect(page.locator(".summary")).toContainText(
    "Decizii verificate · 2 din 2",
  );
  expect(posts).not.toContain("confirm");
  await expect(confirm).toBeDisabled();
  await warning(page).check();
  const submitted = page.waitForRequest((r) => r.url().endsWith("/confirm"));
  await confirm.click();
  expect((await submitted).postDataJSON()).toMatchObject({
    checked_orders: [0, 1],
    accept_warnings: true,
  });
  await expect(page.getByText("Import local confirmat")).toBeVisible();
  const receipt = page.getByRole("region", { name: "Ordere confirmate" });
  const delivery = receipt.getByRole("article", { name: /DKV103/ });
  const loading = receipt.getByRole("article", { name: /DKV509/ });
  const checkResult = async () => {
    await expect(receipt.getByRole("article")).toHaveCount(2);
    for (const text of [
      "LTM8101",
      "GEF 1",
      "0101",
      "GEF 2",
      "0201",
      "Dostavka",
      "Test B",
      "ETA 00:00",
      "Notă fără moment",
      "Compară textul inițial",
    ]) {
      await expect(delivery).toContainText(text);
    }
    await expect(delivery).not.toContainText(/Colectare|03:15|23:40/);
    for (const text of ["LTM8102", "Zagruzka", "Test A", "Test B", "23:40"]) {
      await expect(loading).toContainText(text);
    }
    await expect(receipt.locator("input,button,code")).toHaveCount(0);
    await expect(page.locator(".receipt")).not.toContainText(/Orderul [12]/);
    await expect(
      button(page, /Confirmă importul|Verifică orderele|Trimite la OpenAI/),
    ).toHaveCount(0);
    expect(
      await receipt.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBe(true);
  };
  await checkResult();
  await page.screenshot({
    path: test.info().outputPath("rezultat.png"),
    fullPage: true,
  });
  await page.route("**/toyota/budget", (route) => route.abort());
  await page.reload();
  await checkResult();
  const budget = page.getByRole("complementary");
  await expect(budget).toContainText("Buget indisponibil");
  await expect(budget).toContainText("Estimare locală");
  await expect(budget).toContainText("nu reflectă soldul");
  await budget.getByRole("button", { name: "Consum de tokeni" }).click();
  const dialog = page.getByRole("dialog", {
    name: "Consum raportat de OpenAI",
  });
  await expect(dialog).toContainText("1.800 tokeni");
  await expect(dialog).toContainText("Pag. 1");
  await page.screenshot({ path: test.info().outputPath("consum.png") });
  await dialog.getByRole("button", { name: "Închide" }).click();
  await expect(dialog).toBeHidden();
  expect(posts.filter((v) => v === "recognize")).toHaveLength(1);
  expect(posts.filter((v) => v === "confirm")).toHaveLength(1);
});

test("Listă · pagini neprocesate și continuarea verificării fără repetarea deciziilor", async ({
  page,
}) => {
  const id = await read(page, "partial", 2, true);
  await selectPair(page);
  await group(page, 2).click();
  await expect(progress(page)).toContainText("2 din 2");
  await expect(page.locator(".compactFooter")).toContainText("1 din 2");
  await button(page, "Rezumat").click();
  await expect(page.locator(".pendingPages")).toContainText(
    "Confirmarea este blocată",
  );
  await warning(page).check();
  await expect(button(page, /Confirmă importul/)).toBeDisabled();
  const job = await (await page.request.get(id, { headers })).json();
  const reply = await page.request.post(id + "/confirm", {
    headers,
    data: {
      revision: job.revision,
      checked_orders: [0, 1],
      accept_warnings: true,
    },
  });
  expect(reply.status()).toBe(422);
  expect((await reply.json()).code).toBe("UNPROCESSED_PAGES");
  await button(page, "Analizează alte pagini").click();
  await expect(consent(page)).not.toBeChecked();
  await consent(page).check();
  await send(page).click();
  await expect(progress(page)).toContainText("2 din 4");
  await expect(row(page, 1)).toContainText("Acceptat");
  await expect(check(page, 2)).toHaveCount(0);
  await expect(check(page, 3)).toBeEnabled();
  await expect(check(page, 4)).not.toBeChecked();
  await button(page, "Verificare individuală").click();
  await expect(page.locator(".orderKicker")).toContainText("Orderul 3");
});

test("Listă · revizia altei file respinge grupul fără suprascriere", async ({
  page,
}) => {
  const id = await read(page, "concurent");
  await selectPair(page);
  const job = await (await page.request.get(id, { headers })).json();
  job.draft.orders[1].actions[0].note = "ZAGRUZKA TEST";
  const edited = await page.request.put(id + "/draft", {
    headers,
    data: { revision: job.revision, draft: job.draft },
  });
  expect(edited.status()).toBe(200);
  const response = page.waitForResponse(
    (r) =>
      r.url().endsWith("/compact-review") && r.request().method() === "PUT",
  );
  await group(page, 2).click();
  expect((await response).status()).toBe(409);
  await expect(progress(page)).toContainText("0 din 2");
  await expect(button(page, "Rezumat")).toBeDisabled();
  await button(page, "Încarcă versiunea serverului").click();
  await expect(check(page, 1)).toBeEnabled();
  await expect(check(page, 1)).not.toBeChecked();
  const latest = await (await page.request.get(id, { headers })).json();
  expect(latest.draft.orders[1].actions[0].note).toBe("ZAGRUZKA TEST");
  expect(
    latest.draft.orders.map((o: { decision: string }) => o.decision),
  ).toEqual(["pending", "pending"]);
});

test("Listă · reîncercare locală și decizii individuale împreună cu selecția", async ({
  page,
}) => {
  let calls = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/recognize")) calls++;
  });
  await page.route(
    "**/compact-review",
    (route) => route.fulfill({ status: 503, body: "" }),
    { times: 1 },
  );
  await read(page, "recuperare");
  await expect(page.getByRole("alert")).toContainText(
    "Nu am putut verifica lista",
  );
  await expect(check(page, 1)).toBeDisabled();
  await button(page, "Reîncearcă").click();
  await check(page, 1).check();
  await button(page, "Detalii order 2").click();
  await button(page, "Acceptă orderul").click();
  await expect(row(page, 2)).toContainText("Acceptat");
  await expect(check(page, 1)).toBeChecked();
  const write = page.waitForRequest(
    (r) => r.url().endsWith("/compact-review") && r.method() === "PUT",
  );
  await group(page, 1).click();
  const sent = (await write).postDataJSON();
  expect(sent.reviewed).toHaveLength(1);
  expect(sent.reviewed[0].order_index).toBe(0);
  await expect(page.locator(".summary")).toContainText(
    "Decizii verificate · 2 din 2",
  );
  await button(page, "Înapoi la listă").click();
  await expect(page.locator(".compactRow input")).toHaveCount(0);
  expect(calls).toBe(1);
});

test("Listă · schimbare în altă filă după acceptarea grupului, înainte de confirmare", async ({
  page,
}) => {
  let confirmations = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/confirm")) confirmations++;
  });
  const id = await read(page, "rezumat-depasit");
  await selectPair(page);
  await group(page, 2).click();
  await warning(page).check();
  const submit = button(page, /Confirmă importul/);
  await expect(submit).toBeEnabled();
  const job = await (await page.request.get(id, { headers })).json();
  job.draft.orders[0].actions[0].time = "04:30";
  const edited = await page.request.put(id + "/draft", {
    headers,
    data: { revision: job.revision, draft: job.draft },
  });
  expect(edited.status()).toBe(200);
  await submit.click();
  await expect(page.getByText(/Conflict de revizie/)).toBeVisible();
  expect(confirmations).toBe(0);
  page.once("dialog", (dialog) => dialog.accept());
  await button(page, "Încarcă versiunea serverului").click();
  await expect(progress(page)).toContainText("0 din 2");
  await button(page, "Listă compactă").click();
  await expect(row(page, 1)).toContainText("ETA 04:30");
  await expect(check(page, 1)).not.toBeChecked();
});

test("Rezultat · excludere, indici păstrați și eroare locală la citirea punctelor", async ({
  page,
}) => {
  const writes: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET") writes.push(r.url().split("/").at(-1)!);
  });
  await read(page, "exclus");
  await button(page, "Detalii order 1").click();
  await button(page, "Ignoră orderul").click();
  await check(page, 2).check();
  await group(page, 1).click();
  await warning(page).check();
  await button(page, "Confirmă importul · 1 order").click();
  const receipt = page.getByRole("region", { name: "Ordere confirmate" });
  await expect(receipt.getByRole("article")).toHaveCount(1);
  await expect(receipt).toContainText("DKV509");
  await expect(receipt).toContainText("LTM8102");
  await expect(receipt).toContainText("Test B");
  await expect(receipt).not.toContainText(/LTM8101|DKV103|ETA 00:00/);
  const before = [...writes];
  await page.route(
    "**/dkv-points",
    (r) => r.fulfill({ status: 503, body: "" }),
    { times: 1 },
  );
  await page.reload();
  await expect(page.getByRole("alert")).toContainText(
    "Punctele fixe nu au putut fi verificate",
  );
  await expect(receipt).toContainText("23:40");
  await expect(receipt).toContainText("Compară textul inițial");
  await button(page, "Reîncearcă verificarea punctelor").click();
  await expect(receipt).toContainText("Test B");
  await expect(page.getByRole("alert")).toHaveCount(0);
  expect(writes).toEqual(before);
});

test("Rezultat · șase ordere pe trei pagini, cu linii repetate și consum parțial", async ({
  page,
}) => {
  test.setTimeout(60000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST") posts.push(r.url().split("/").at(-1)!);
  });
  const id = await read(page, "trei-pagini", 3);
  for (let pair = 0; pair < 3; pair++) {
    if (pair) {
      await button(page, /Analizează alte pagini/).click();
      await consent(page).check();
      await send(page).click();
    }
    await check(page, 2 * pair + 1).check();
    await check(page, 2 * pair + 2).check();
    await group(page, 2).click();
  }
  await warning(page).check();
  await button(page, "Confirmă importul · 6 ordere").click();
  const receipt = page.getByRole("region", { name: "Ordere confirmate" });
  await expect(receipt.getByRole("article")).toHaveCount(6);
  await expect(receipt.getByRole("article", { name: /DKV103/ })).toHaveCount(3);
  await expect(receipt.getByRole("article", { name: /DKV509/ })).toHaveCount(3);
  await expect(receipt.getByText("Test B", { exact: true })).toHaveCount(3);
  for (const pageNumber of [1, 2, 3])
    await expect(
      receipt.getByText("Pag. " + pageNumber, { exact: true }),
    ).toHaveCount(2);
  await page.screenshot({
    path: test.info().outputPath("sase-ordere.png"),
    fullPage: true,
  });
  const usage = button(page, "Consum de tokeni");
  const dialog = page.getByRole("dialog");
  await usage.click();
  await expect(dialog).toContainText("5.400 tokeni");
  for (const n of [1, 2, 3])
    await expect(dialog).toContainText("Pag. " + n + " ·");
  await page.keyboard.press("Escape");
  // La redeschidere simulăm numai răspunsul de citire. O încercare fără
  // raport nu trebuie însumată în client și nici afișată drept cost zero.
  await page.route(id, async (route) => {
    const response = await route.fetch();
    const job = await response.json();
    job.openai_batches.unshift({
      pages: [1, 2],
      model: "model-test",
      prompt_version: "test",
      usage: null,
      error_code: "USAGE_UNKNOWN",
    });
    await route.fulfill({ response, json: job });
  });
  await page.reload();
  await expect(receipt.getByRole("article")).toHaveCount(6);
  await expect(page.getByRole("complementary")).toContainText(
    "Consum raportat parțial",
  );
  await usage.click();
  await expect(dialog).toContainText("5.400 tokeni");
  await expect(dialog).toContainText("Pag. 1, 2 · model-test · Nereușit");
  await expect(dialog).toContainText("Fără consum raportat");
  await expect(dialog).not.toContainText(/\b0 tokeni/);
  await page.keyboard.press("Escape");
  expect(posts.filter((v) => v === "recognize")).toHaveLength(3);
  expect(posts.filter((v) => v === "confirm")).toHaveLength(1);
});

test("Rezultat · ETA eliminată din ciornă rămâne absentă, inclusiv după reîncărcare", async ({
  page,
}) => {
  await read(page, "fara-eta");
  await button(page, "Detalii order 1").click();
  await page.locator(".corrections > summary").click();
  await page.getByLabel("Ora de sosire la TMMF", { exact: true }).fill("");
  await button(page, "Salvează ciorna").click();
  await expect(page.getByText(/Ciornă salvată/)).toBeVisible();
  await button(page, "Acceptă orderul").click();
  await check(page, 2).check();
  await group(page, 1).click();
  await warning(page).check();
  await button(page, "Confirmă importul · 2 ordere").click();
  const delivery = page
    .getByRole("region", { name: "Ordere confirmate" })
    .getByRole("article", { name: /DKV103/ });
  for (let visit = 0; visit < 2; visit++) {
    if (visit) await page.reload();
    await expect(delivery).toContainText("Test B");
    await expect(delivery).toContainText("Fără oră");
    await expect(delivery).toContainText(
      "Verifică sus în stânga ora de sosire",
    );
    await expect(delivery).not.toContainText(/00:00|23:40/);
  }
});
