import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";

// Instanța temporară din ui_test_server.py folosește transportul fictiv.
const home = "http://127.0.0.1:8768/toyota/import#session=playwright-session";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const panel = (page: Page) => page.locator(".review .dkvPoints");
const receipt = (page: Page) =>
  page.getByRole("region", { name: "Referințe DKV locale" });

async function upload(page: Page, label: string) {
  const python =
    process.platform === "win32"
      ? ".venv\\Scripts\\python.exe"
      : ".venv/bin/python";
  const pdf = execFileSync(
    python,
    [
      "-B",
      "-c",
      "from test_openai_orders import document; import sys; sys.stdout.buffer.write(document(1))",
    ],
    { cwd: ".." },
  );
  await page.locator("input[type=file]").setInputFiles({
    name: "puncte-test.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.concat([pdf, Buffer.from("\n% synthetic-" + label + "\n")]),
  });
}

async function read(page: Page, label: string, family = "DKV1") {
  await upload(page, label);
  if (family === "DKV1") {
    await button(page, "Verifică accesul").click();
    await page.getByLabel("Model OpenAI").selectOption("gpt-6.2-sol");
  }
  await page.getByRole("checkbox", { name: /Am dreptul/ }).check();
  await page.getByRole("button", { name: /Trimite la OpenAI/ }).click();
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
}

async function confirm(page: Page) {
  const submit = button(page, "Confirmă importul · 1 order");
  await expect(submit).toBeDisabled();
  await page.getByRole("checkbox", { name: /Am consultat/ }).check();
  const reply = page.waitForResponse((r) => r.url().endsWith("/confirm"));
  await submit.click();
  await expect(receipt(page)).toBeVisible();
  return (await reply).json();
}

async function deliveries(page: Page, label: string) {
  await page.goto(home);
  await upload(page, label);
  await button(page, "Verifică accesul").click();
  await page.getByLabel("Model OpenAI").selectOption("gpt-6.3-astra");
  await page.getByRole("checkbox", { name: /Am dreptul/ }).check();
  await page.getByRole("button", { name: /Trimite la OpenAI/ }).click();
  await expect(page.locator(".reviewProgress")).toContainText("0 din 2");
  await button(page, "Verificare individuală").click();
}

test("DOSTAVKA · două ordere cu 1, 2, 1, 2, livrare prezentă sau lipsă și ETA 00:00", async ({
  page,
}) => {
  test.setTimeout(60000);
  let calls = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/recognize")) calls++;
  });
  await deliveries(page, "livrari");
  const card = panel(page);
  const dispatch = page.getByRole("group", { name: "Sarcina DKV" });
  await expect(dispatch).toContainText("TMMF");
  await expect(dispatch).toContainText("ETA 00:00");
  await expect(card).toContainText("Livrare fără referință");
  await expect(card).toContainText("ETA 00:00");
  await expect(card).toContainText("Test B");
  await expect(card).not.toContainText(
    /Colectare|Punct în plus|Traseu conform|23:40|03:15/,
  );
  await expect(
    card.locator(".dkvCompare > div").last().locator("li"),
  ).toHaveCount(1);
  await card.scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath("livrare.png") });
  await button(page, "Verifică Livrare · punctul 5").click();
  await expect(page.getByLabel("Punct 5", { exact: true })).toBeFocused();
  await expect(page.getByLabel("Punct 1", { exact: true })).toBeHidden();
  await page.locator(".corrections .cancelled > summary").click();
  await expect(page.getByLabel("Punct 1", { exact: true })).toHaveValue(
    "Colectare test 1",
  );
  await page.locator(".corrections > summary").click();
  await button(page, "Acceptă orderul").click();
  await expect(page.locator(".orderKicker")).toContainText("Orderul 2");
  await expect(card).toContainText("Livrare lipsă");
  await expect(card).toContainText("Nicio livrare identificată");
  await expect(card).not.toContainText(
    /Colectare|Punct în plus|Traseu conform|Test B/,
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await card.scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath("livrare-lipsa.png") });
  await button(page, "Acceptă orderul").click();
  const summary = page.locator(".summary");
  await expect(summary).toContainText("Livrare · Test B · ETA 00:00");
  await expect(summary).toContainText("Livrare · Lipsă · ETA 00:00");
  await expect(summary).not.toContainText(
    /Colectare test|în plus|Prima referință/,
  );
  await expect(
    summary.locator(".notice").filter({ hasText: /Livrarea lipsește/ }),
  ).toHaveCount(1);
  await page.getByRole("checkbox", { name: /Am consultat/ }).check();
  const reply = page.waitForResponse((r) => r.url().endsWith("/confirm"));
  await button(page, "Confirmă importul · 2 ordere").click();
  const done = await (await reply).json();
  expect(done.extraction.orders[0].stops).toHaveLength(5);
  expect(done.draft.orders[1].stops).toHaveLength(4);
  const saved = page
    .getByRole("region", { name: "Ordere confirmate" })
    .getByRole("article");
  await expect(saved).toHaveCount(2);
  await expect(saved.first()).toContainText("Test B");
  await expect(saved.last()).toContainText("Livrare lipsă");
  await expect(saved.last()).toContainText("ETA 00:00");
  await expect(saved.last()).toContainText("Livrarea lipsește");
  await expect(saved.last()).not.toContainText(/Colectare test|Test B|23:40/);
  await expect(receipt(page)).toContainText("Livrare lipsă");
  await expect(receipt(page)).not.toContainText(
    /Colectare test|Schimbă referința|Stabilește referința/,
  );
  await button(page, "Închide importul").click();
  await upload(page, "livrari");
  await expect(receipt(page)).toContainText("cu această livrare · 1");
  expect(calls).toBe(1);
});

test("DKV5 · corectarea livrării, ETA absentă și schimbarea statutului în editor", async ({
  page,
}) => {
  test.setTimeout(60000);
  await deliveries(page, "statut");
  const card = panel(page);
  const edit = page.locator(".corrections > summary");
  const save = button(page, "Salvează ciorna");
  const task = page.getByLabel("Acțiune", { exact: true });
  const note = page.getByLabel("Nota 1", { exact: true });
  const point = page.getByLabel("Punct 5", { exact: true });
  await expect(card).toContainText("ETA 00:00");
  await edit.click();
  await page.getByLabel("Linie", { exact: true }).fill("DKV5 08");
  await page.getByLabel("Ora de sosire la TMMF", { exact: true }).fill("");
  await point.fill("Destinație ?");
  await expect(card).toContainText("Salvează ciorna");
  await save.click();
  await expect(card).toContainText("Puncte fixe · DKV5");
  await expect(card).toContainText("Livrare de verificat");
  await expect(card).toContainText("Fără oră");
  await expect(card).not.toContainText(/Colectare|în plus|00:00|23:40|03:15/);
  await edit.click();
  await point.fill("Test B");
  await button(page, "+ Punct").click();
  await page.getByLabel("Punct 6", { exact: true }).fill("Alternativă test");
  await page
    .getByLabel("Tip punct", { exact: true })
    .last()
    .selectOption("delivery");
  await save.click();
  await expect(card).toContainText("Apar mai multe livrări");
  await edit.click();
  const link = page.getByLabel("Punct asociat");
  await expect(link.locator("option")).toHaveCount(3);
  await link.selectOption("4");
  await save.click();
  await expect(card).toContainText("Livrare fără referință");
  await expect(card).toContainText("Test B");
  await expect(card).not.toContainText(/Alternativă test|Colectare|în plus/);
  await edit.click();
  await task.selectOption("zagruzka");
  await note.fill("ZAGRUZKA");
  await expect(card).toContainText("Salvează ciorna");
  await save.click();
  await expect(card).toContainText("Punct în plus");
  await expect(
    card.locator(".dkvCompare > div").first().locator("li"),
  ).toHaveCount(6);
  await expect(
    card.locator(".dkvCompare > div").last().locator("li"),
  ).toHaveCount(2);
  await edit.click();
  await expect(
    page.getByLabel("Locul primei încărcări", { exact: true }),
  ).toBeVisible();
  await task.selectOption("check");
  await note.fill("Check");
  await save.click();
  await expect(card).toContainText("Statut de verificat");
  await expect(card).toContainText("Etapa activă nu este clară");
  await expect(card).not.toContainText(
    /Traseu conform|Etapa așteptată|ETA 00:00/,
  );
});

test("Puncte DKV · prima confirmare, alternativă, redeschidere și schimbare explicită", async ({
  page,
  request,
}) => {
  test.setTimeout(90000);
  const errors: string[] = [];
  let recognitions = 0,
    confirmations = 0,
    changes = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (r.url().endsWith("/recognize")) recognitions++;
    if (r.url().endsWith("/confirm")) confirmations++;
    if (r.method() === "PUT" && r.url().endsWith("/dkv-points")) changes++;
  });
  await page.goto(home);
  const response = page.waitForResponse((r) => r.url().endsWith("/dkv-points"));
  await read(page, "a");
  const initial = await response;
  expect(initial.headers()["cache-control"]).toBe("no-store");
  expect((await request.get(initial.url())).status()).toBe(403);
  const fake = { "X-Toyota-Session": "playwright-session" };
  const cmd = {
    order_index: 0,
    reference_version: 0,
    revision: (await initial.json()).revision,
  };
  expect(
    (await request.put(initial.url(), { headers: fake, data: cmd })).status(),
  ).toBe(409);
  expect(
    (
      await request.put(initial.url(), {
        headers: fake,
        data: { ...cmd, sites: ["Alt punct"] },
      })
    ).status(),
  ).toBe(422);
  await expect(panel(page)).toContainText("Fără referință");
  await panel(page).locator("summary").click();
  await expect(panel(page)).toContainText("Colectare 1");
  await expect(panel(page)).toContainText("Colectare 2");
  await expect(panel(page)).toContainText("Livrare");
  await expect(panel(page)).not.toContainText("Parcare A");
  await button(page, "Acceptă orderul").click();
  await expect(page.locator(".orderRow")).toContainText(
    "Prima referință la confirmare",
  );
  const first = await confirm(page);
  await expect(receipt(page)).toContainText("Referință locală");
  expect(first.operations[0].stages[0].time).toBe("23:30");
  await button(page, "Închide importul").click();

  await read(page, "b");
  await expect(panel(page)).toContainText("Traseu conform");
  await panel(page).locator("summary").click();
  await button(page, "Verifică Colectare 2 · punctul 3").click();
  const place = page.getByLabel("Punct 3", { exact: true });
  await expect(place).toBeFocused();
  await place.fill("Depozit alternativ test");
  await expect(panel(page)).toContainText("Salvează ciorna");
  await button(page, "Salvează ciorna").click();
  await expect(panel(page)).toContainText("Punct diferit");
  await expect(panel(page)).toContainText("Depozit Sud");
  await expect(panel(page)).toContainText("Depozit alternativ test");
  await expect(panel(page)).not.toContainText("23:30");
  await panel(page).scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath("puncte-desktop.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  await panel(page).scrollIntoViewIfNeeded();
  expect(
    await panel(page).evaluate((el) => el.scrollWidth <= el.clientWidth),
  ).toBe(true);
  await page.screenshot({ path: test.info().outputPath("puncte-mobil.png") });
  await button(page, "Acceptă orderul").click();
  const warning = page
    .locator(".summary .notice")
    .filter({ hasText: /DKV1.*colectarea 2/ });
  await expect(warning).toBeVisible();
  await warning.click();
  await expect(panel(page)).toBeInViewport();
  await button(page, "Rezumat").click();
  const second = await confirm(page);
  expect(second.draft.orders[0].stops[2].site).toBe("Depozit alternativ test");
  expect(second.extraction.orders[0].stops[2].site.raw).toBe("Depozit Sud");
  expect(second.operations[0].stages).toEqual(first.operations[0].stages);
  const replace = button(page, "Schimbă referința DKV1");
  await replace.click();
  await button(page, "Renunță").click();
  expect(changes).toBe(0);
  await button(page, "Închide importul").click();
  await upload(page, "b");
  await expect(receipt(page)).toContainText("Punct diferit");
  await expect(receipt(page)).toContainText("în această ordine · 1");
  await replace.click();
  const put = page.waitForResponse(
    (r) => r.url().endsWith("/dkv-points") && r.request().method() === "PUT",
  );
  await button(page, "Confirmă referința DKV1").click();
  const updated = await put;
  expect(updated.request().postDataJSON()).toEqual({
    order_index: 0,
    revision: second.revision,
    reference_version: 1,
  });
  await expect(receipt(page)).toContainText("a fost salvată local");
  expect(
    (
      await request.put(updated.url(), {
        headers: fake,
        data: updated.request().postDataJSON(),
      })
    ).status(),
  ).toBe(409);
  await button(page, "Închide importul").click();

  await read(page, "c");
  await expect(panel(page)).toContainText("Punct diferit");
  await expect(panel(page).locator(".dkvCompare > div").last()).toContainText(
    "Depozit alternativ test",
  );
  await expect(page.locator(".reviewProgress")).toContainText("0 din 1");
  await button(page, "Acceptă orderul").click();
  await expect(warning).toBeVisible();
  const consent = page.getByRole("checkbox", { name: /Am consultat/ });
  await consent.check();
  // Altă fereastră alege între timp primul order deja confirmat.
  const back = await request.put(initial.url(), {
    headers: fake,
    data: { order_index: 0, revision: first.revision, reference_version: 2 },
  });
  expect(back.status()).toBe(200);
  await button(page, "Confirmă importul · 1 order").click();
  await expect(page.getByRole("alert")).toContainText(
    "Referința DKV s-a schimbat",
  );
  await expect(warning).toHaveCount(0);
  await expect(consent).not.toBeChecked();
  expect(confirmations).toBe(2);
  await confirm(page);
  await expect(receipt(page)).toContainText("în această ordine · 2");
  expect(changes).toBe(1);
  expect(recognitions).toBe(3);
  expect(errors).toEqual([]);
});

test("Puncte DKV · lipsă, neclaritate, linie din altă familie și reîncercare locală", async ({
  page,
}) => {
  test.setTimeout(45000);
  await page.goto(home);
  await page.route(
    "**/dkv-points",
    (route) =>
      route.fulfill({
        status: 503,
        json: { code: "STORAGE_UNAVAILABLE", message: "Test", issues: [] },
      }),
    { times: 1 },
  );
  await read(page, "d", "DKV5");
  await button(page, "Reîncearcă verificarea punctelor").click();
  await expect(panel(page)).toContainText("Puncte fixe · DKV5");
  await panel(page).locator("summary").click();
  await expect(panel(page)).not.toContainText("Colectare 2");
  await button(page, "Verifică Colectare 1 · punctul 1").click();
  await page
    .getByLabel("Locul primei încărcări", { exact: true })
    .fill("Punct ? test");
  await button(page, "Salvează ciorna").click();
  await expect(panel(page)).toContainText("Punct neclar");
  await expect(panel(page)).toContainText("nu poate deveni referință");
  await page.getByText("Corectează datele", { exact: true }).click();
  await page
    .getByLabel("Tip punct", { exact: true })
    .first()
    .selectOption("parking");
  await button(page, "Salvează ciorna").click();
  await expect(panel(page)).toContainText("Punct lipsă");
  await page.getByText("Corectează datele", { exact: true }).click();
  await page.getByLabel("Linie", { exact: true }).fill("CAP009");
  await button(page, "Salvează ciorna").click();
  await expect(
    page.getByRole("region", { name: "Catalog local" }),
  ).toContainText("CAP009");
  await expect(panel(page)).toHaveCount(0);
});

test("Puncte DKV · două variante în primul import se păstrează până la alegerea explicită", async ({
  page,
}) => {
  test.setTimeout(60000);
  await page.goto(home);
  await read(page, "e", "DKV5");
  await expect(panel(page)).toContainText("Fără referință");
  await page.locator(".pageTools > summary").click();
  page.once("dialog", (d) => d.accept());
  await button(page, "Separă").click();
  await button(page, "Salvează ciorna").click();
  await expect(page.locator(".orderKicker")).toContainText("Orderul 2");
  await page.getByText("Corectează datele", { exact: true }).click();
  await page
    .getByLabel("Locul primei încărcări", { exact: true })
    .fill("Colectare fictivă B");
  await button(page, "Salvează ciorna").click();
  await button(page, "Acceptă orderul").click();
  await expect(page.locator(".orderKicker")).toContainText("Orderul 1");
  await expect(panel(page)).toContainText("Variante de verificat");
  await button(page, "Acceptă orderul").click();
  await expect(
    page.locator(".notice").filter({ hasText: /mai multe variante/ }),
  ).toHaveCount(2);
  await page.getByRole("checkbox", { name: /Am consultat/ }).check();
  await button(page, "Confirmă importul · 2 ordere").click();
  const choices = button(page, "Stabilește referința DKV5");
  await expect(choices).toHaveCount(2);
  await choices.last().click();
  await expect(receipt(page)).toContainText(
    "Folosești traseul Colectare fictivă B → Test B",
  );
  await button(page, "Confirmă referința DKV5").click();
  await expect(receipt(page)).toContainText("a fost salvată local");
  await expect(choices).toHaveCount(0);
  await expect(receipt(page).locator("details").first()).toContainText(
    "Punct diferit",
  );
  await expect(receipt(page).locator("details").last()).toContainText(
    "Referință locală",
  );
  await button(page, "Închide importul").click();
  await read(page, "f", "DKV5");
  await expect(panel(page)).toContainText("Punct diferit");
  await expect(panel(page).locator(".dkvCompare > div").last()).toContainText(
    "Colectare fictivă B",
  );
  await expect(panel(page)).toContainText("în această ordine · 1");
});
