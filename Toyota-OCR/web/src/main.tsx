import { Dispatch } from "./Dispatch";
import { count, Receipt } from "./Summary";
import { tasks, trailer, when, continuedChecks } from "./reviewModel";
import { lazy, Suspense } from "react";
import "@fontsource-variable/inter";
import { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Truck,
  Moon,
  Upload,
  FileText,
  ShieldCheck,
  FlaskConical,
  ScanLine,
  Check,
  ArrowRight,
  X,
  LoaderCircle,
  FileCheck2,
  Sparkles,
} from "lucide-react";
import {
  Access,
  Consumption,
  describeError,
  PagePicker,
  useModel,
} from "./OpenAI";
import {
  api,
  analyzedPages,
  type ImportMode,
  modeAllowed,
  modeName,
  ToyotaError,
  waitForReview,
} from "./api/toyota";
import type { Job, Settings, Plan, Snapshot } from "./api/contract";
import { Budget, fmt } from "./Budget";
import "./style.css";

const sample = "Toyota-DEMO.pdf";
const key = "toyota.demo";
type Source = {
  mode?: ImportMode;
  local?: boolean;
  name: string;
  size: number;
  id: string;
};
const blocked =
  "Import blocat. Verifică modul de lucru și repornește serverul corect.";
const failures: Record<string, string> = {
  OCR_LANGUAGE:
    "Instalează componenta OCR Windows pentru engleză sau rusă, apoi reîncearcă.",
  OCR_ENGINE:
    "Motorul OCR Windows nu a pornit. Verifică limbile OCR și accesul la Windows PowerShell.",
  OCR_TIMEOUT:
    "Recunoașterea a depășit timpul disponibil. Încearcă un PDF mai mic.",
  OCR_PAGE_COUNT:
    "Numărul paginilor citite diferă de original. Verifică PDF-ul.",
};
const reasons: Record<string, string> = {
  SHARED_PAGE: "Pagină comună",
  TEMPLATE_OR_LINE: "Șablon sau linie",
};
const Review = lazy(() => import("./Review"));
function Results({ job }: { job: Job }) {
  const orders = job.draft?.orders ?? [];
  const analyzed = analyzedPages(job);
  const unassigned =
    job.draft?.unassigned_pages.filter(
      (n) => job.mode !== "private" || analyzed.has(n),
    ) ?? [];
  return (
    <>
      <h2>
        <FileCheck2 />
        {count(orders.length)} · {pages(job)}
      </h2>
      {job.mode === "private" && (
        <p>
          Pagini analizate de OpenAI · {analyzed.size} din {job.page_count}.
          {analyzed.size < job.page_count &&
            " Poți analiza paginile rămase sau le poți verifica manual înainte de confirmare."}
        </p>
      )}
      {!!unassigned.length && (
        <p className="pendingPages">
          Pagini neatribuite · {unassigned.join(", ")}. Verifică originalul și
          atribuie paginile manual dacă este cazul.
        </p>
      )}
      {job.ocr_pages?.some((p) => p.status === "failed") && (
        <p role="alert">
          OCR nereușit pe paginile{" "}
          {job.ocr_pages
            .filter((p) => p.status === "failed")
            .map((p) => p.page)
            .join(", ")}
          . Consultă PDF-ul.
        </p>
      )}
      {orders.map((order, i) => {
        const op = job.operations.find((o) => o.order_index === i);
        return (
          <article key={i}>
            <b>
              Orderul {i + 1} · {order.order_ref || "Nespecificat"}
            </b>
            <div className="fields">
              {Object.entries({
                Camion:
                  job.mode !== "demo"
                    ? order.truck
                    : op?.fleet_number || order.truck,
                Linie: op?.line_number || order.route,
                Remorcă:
                  job.mode === "private"
                    ? trailer(order, op)
                    : op?.tour_trailer || op?.current_trailer || order.trailer,
                Pagini: order.pages.join(", "),
              }).map(([k, v]) => (
                <div key={k}>
                  <small>{k}</small>
                  {v || "Nespecificat"}
                </div>
              ))}
            </div>
            {job.mode === "private" &&
              order.decision !== "exclude" &&
              (op?.dkv_dispatch ? (
                <Dispatch order={order} operation={op} />
              ) : (
                <div className="orderNotes">
                  {op?.stages.length ? (
                    op.stages.map((stage) => (
                      <div key={stage.action_index}>
                        <small>
                          Instrucțiune din colț · {tasks[stage.task]} ·{" "}
                          {when(stage)}
                        </small>
                        {order.actions[stage.action_index]?.note ||
                          "Verifică scrisul în original"}
                      </div>
                    ))
                  ) : (
                    <small>
                      Verifică instrucțiunile și programul în original.
                    </small>
                  )}
                  {op?.stop_times_suppressed && (
                    <small>Orele din programul de jos sunt anulate.</small>
                  )}
                </div>
              ))}
          </article>
        );
      })}
    </>
  );
}
function pages(job: Job) {
  return job.page_count === 1 ? "1 pagină" : job.page_count + " pagini";
}
function App() {
  const [mode, setMode] = useState<ImportMode>("demo");
  const local = mode === "local_review";
  const ai = mode === "private";
  const [settings, setSettings] = useState<Settings>();
  const choice = useModel(settings, setSettings);
  const [budget, setBudget] = useState<Snapshot | null>();
  const [source, setSource] = useState<Source>();
  const [job, setJob] = useState<Job>();
  const [review, setReview] = useState(false);
  const [pickMore, setPickMore] = useState(false);
  const [firstNewOrder, setFirstNewOrder] = useState<number>();
  // În memorie, doar în fila și importul curent. O revizie din altă filă
  // sau o redeschidere cere o verificare nouă.
  const [progress, setProgress] = useState<{
    id: string;
    revision: number;
    checked: number[];
  }>();
  const checked =
    job && progress?.id === job.id && progress.revision === job.revision
      ? progress.checked
      : [];
  const [plan, setPlan] = useState<Plan>();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [drag, setDrag] = useState(false);
  const [time, setTime] = useState(new Date());
  const input = useRef<HTMLInputElement>(null);
  const lock = useRef(false);
  const life = useRef(new AbortController());
  const signal = life.current.signal;
  const enabled = settings && modeAllowed(settings, mode);
  async function refresh() {
    try {
      setBudget(
        await api.budget(AbortSignal.any([signal, AbortSignal.timeout(6000)])),
      );
    } catch {
      if (!signal.aborted) setBudget(null);
    }
  }
  async function configure() {
    const s = await api.settings(signal);
    setSettings(s);
    if (!modeAllowed(s, "demo")) throw Error(blocked);
    return s;
  }
  async function run(label: string, action: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(label);
    setError("");
    try {
      await action();
    } catch (e) {
      if (!signal.aborted)
        setError(
          e instanceof ToyotaError
            ? e.message
            : e instanceof TypeError
              ? "Conexiune întreruptă. Verifică serverul local."
              : (e as Error).message,
        );
    } finally {
      lock.current = false;
      setBusy("");
    }
  }
  async function show(j: Job): Promise<Job> {
    if (j.mode === "openai_test") throw Error(blocked);
    setMode(j.mode);
    setJob(j);
    setPlan(undefined);
    if (j.status === "processing") {
      setBusy(
        j.mode === "private"
          ? "OpenAI analizează paginile selectate…"
          : j.mode === "local_review"
            ? "Windows citește paginile…"
            : "Recunoaștere simulată…",
      );
      return show(await waitForReview(api, j, signal));
    }
    if (
      j.status === "uploaded" ||
      (j.mode === "private" && j.status !== "confirmed")
    ) {
      const next = await api.plan(j.id, signal);
      if (
        next.external_call ||
        (j.mode === "private" && next.basis !== "selected_pages")
      )
        throw Error(blocked);
      setPlan(next);
    }
    if (j.status === "failed" && j.mode !== "private")
      throw Error(failures[j.error_code ?? ""] ?? "Recunoașterea a eșuat.");
    void refresh();
    return j;
  }
  function sendPages(pages: number[]) {
    if (!job || job.mode !== "private" || !plan?.items.length) return;
    void run("Verificare…", async () => {
      const config = await configure();
      if (
        !modeAllowed(config, "private") ||
        !config.openai_configured ||
        !choice.model ||
        !(config.openai_models ?? [config.openai_model]).includes(choice.model)
      )
        throw Error(blocked);
      const selected = await api.plan(job.id, signal, choice.model);
      const item = selected.items[0];
      if (
        selected.external_call ||
        selected.basis !== "selected_pages" ||
        item?.model !== choice.model ||
        item.group !== plan.items[0].group ||
        item.max_output_tokens !== plan.items[0].max_output_tokens ||
        !pages.every((p) => item.pages.includes(p))
      )
        throw Error(blocked);
      const result = await show(
        await api.recognizeOpenAI(
          job.id,
          job.revision,
          pages,
          choice.model,
          signal,
        ),
      );
      setPickMore(false);
      if (result.status === "review" && result.draft && result.id === job.id) {
        setProgress({
          id: result.id,
          revision: result.revision,
          checked: continuedChecks(job, result, checked),
        });
        if (
          !result.error_code &&
          result.draft.orders.length > (job.draft?.orders.length ?? 0)
        ) {
          setFirstNewOrder(job.draft?.orders.length ?? 0);
          window.scrollTo(0, 0);
          setReview(true);
        }
      }
    });
  }
  function restore() {
    void run("Verificare…", async () => {
      const s = await configure();
      const saved = sessionStorage.getItem(key);
      if (!saved) setMode(s.mode === "private" ? "private" : "demo");
      if (saved) {
        const src: Source = JSON.parse(saved);
        setSource(src);
        setMode(src.mode ?? (src.local ? "local_review" : "demo"));
        let current: Job;
        try {
          current = await api.job(src.id, signal);
        } catch (e) {
          if (!(
            e instanceof ToyotaError &&
            e.status === 404 &&
            e.problem.code === "NOT_FOUND"
          ))
            throw e;
          sessionStorage.removeItem(key);
          setSource(undefined);
          setJob(undefined);
          setPlan(undefined);
          setError(
            src.local || src.mode === "private" || src.mode === "local_review"
              ? "Importul lipsește din baza locală. Alege din nou PDF-ul."
              : "Importul anterior lipsește din baza locală. Alege din nou PDF-ul de test.",
          );
          return;
        }
        if (!modeAllowed(s, current.mode)) throw Error(blocked);
        await show(current);
      }
    });
  }
  useEffect(() => {
    restore();
    void refresh();
    const timer = setInterval(() => {
      setTime(new Date());
      void refresh();
    }, 30000);
    const stop = () => life.current.abort();
    const resume = (event: PageTransitionEvent) => {
      if (event.persisted) location.reload();
    };
    window.addEventListener("pagehide", stop);
    window.addEventListener("pageshow", resume);
    return () => {
      stop();
      clearInterval(timer);
      window.removeEventListener("pagehide", stop);
      window.removeEventListener("pageshow", resume);
    };
  }, []);
  function select(file?: File) {
    if (!enabled || source || (!file && mode !== "demo")) return;
    void run("Verificare PDF…", async () => {
      const s = await configure();
      const pdf =
        file ??
        new File(
          [await (await fetch("/" + sample, { signal })).blob()],
          sample,
          { type: "application/pdf" },
        );
      if (pdf.size > s.max_bytes)
        throw Error("Fișierul depășește limita permisă.");
      if (!modeAllowed(s, mode)) throw Error(blocked);
      const j = ai
        ? await api.uploadOpenAI(pdf, signal)
        : local
          ? await api.uploadLocal(pdf, signal)
          : await api.uploadDemo(pdf, signal);
      if (j.mode !== mode) throw Error(blocked);
      const src = { mode, name: pdf.name, size: pdf.size, id: j.id };
      setSource(src);
      sessionStorage.setItem(key, JSON.stringify(src));
      await show(j);
    });
  }
  useEffect(() => {
    const over = (e: DragEvent) => {
      e.preventDefault();
      setDrag(true);
    };
    const leave = (e: DragEvent) => {
      if (!e.relatedTarget) setDrag(false);
    };
    const drop = (e: DragEvent) => {
      e.preventDefault();
      setDrag(false);
      if (e.dataTransfer?.files.length) select(e.dataTransfer.files[0]);
    };
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  });
  if (review && job?.status === "review" && job.draft && job.extraction)
    return (
      <Suspense fallback={<main>Se deschide orderul…</main>}>
        <Review
          job={job}
          saved={setJob}
          initialChecks={checked}
          firstNewOrder={firstNewOrder}
          back={(decisions, more = false) => {
            setReview(false);
            setFirstNewOrder(undefined);
            setPickMore(more);
            window.scrollTo(0, 0);
            if (job.mode === "private") {
              setProgress({
                id: job.id,
                revision: job.revision,
                checked: decisions,
              });
              restore();
            }
          }}
        />
      </Suspense>
    );
  const done = job?.status === "review" || job?.status === "confirmed";
  const confirmed = ai && job?.status === "confirmed";
  const choices: [ImportMode, string, typeof ScanLine][] = [];
  if (settings?.mode === "private")
    choices.push(["private", "OpenAI", Sparkles]);
  if (settings?.local_ocr)
    choices.push(["local_review", "OCR local", ScanLine]);
  choices.push(["demo", "Demo", FlaskConical]);
  const step = done ? 2 : source ? 1 : 0;
  return (
    <>
      <header>
        <nav>
          <i>
            <Truck />
          </i>
          Transport Control Center
          <span className="clock">
            <Moon />
            {time.toLocaleTimeString("ro-RO", {
              hour: "2-digit",
              minute: "2-digit",
            })}
          </span>
        </nav>
      </header>
      <main className={confirmed ? "confirmedImport" : undefined}>
        <div className="title">
          <h1>
            Toyota <em>/</em> Import OCR
          </h1>
          <label>
            {ai ? <Sparkles /> : local ? <ShieldCheck /> : <FlaskConical />}
            {settings && !enabled ? "Mod blocat" : modeName(mode)}
          </label>
        </div>
        {!confirmed && <p>Importă PDF-ul și verifică orderele de transport.</p>}
        <div className="layout">
          <section>
            <div className="steps">
              {["Import PDF", "Recunoaștere", "Rezultate"].map((t, i) => (
                <div key={t} className={i <= step ? "active" : ""}>
                  <i>{i < step ? <Check /> : i + 1}</i>
                  {t}
                </div>
              ))}
            </div>
            {source ? (
              <>
                <div className="file">
                  <FileText />
                  <div>
                    {source.name}
                    <small>
                      {(source.size / 1024).toFixed(1)} KiB{" "}
                      {job && " · " + pages(job)}
                    </small>
                  </div>
                  <button
                    disabled={!!busy}
                    aria-label={
                      local || ai ? "Închide importul" : "Elimină fișierul"
                    }
                    title="Închide importul. Datele rămân salvate local."
                    onClick={() => {
                      sessionStorage.removeItem(key);
                      setProgress(undefined);
                      setPickMore(false);
                      setSource(undefined);
                      setJob(undefined);
                      setPlan(undefined);
                      setError("");
                    }}
                  >
                    <X />
                  </button>
                </div>
                {ai && job?.error_code && (
                  <div role="alert">{describeError(job.error_code)}</div>
                )}
                {job?.status === "confirmed" ? (
                  <Receipt job={job} />
                ) : (
                  done && <Results job={job} />
                )}
                {job?.status === "review" && (
                  <button
                    className="primary"
                    disabled={!!busy}
                    onClick={() => {
                      window.scrollTo(0, 0);
                      setReview(true);
                    }}
                  >
                    Verifică orderele <ArrowRight />
                  </button>
                )}
                {ai &&
                  job &&
                  job.status !== "confirmed" &&
                  settings &&
                  plan?.items[0] &&
                  !error && (
                    <PagePicker
                      key={job.id + "-" + job.revision}
                      job={job}
                      plan={plan.items[0]}
                      choice={choice}
                      settings={settings}
                      budget={budget}
                      busy={!!busy}
                      send={sendPages}
                      expandOnMount={pickMore}
                    />
                  )}
                {!ai &&
                  ((job?.status === "uploaded" && plan && !error) ||
                    (local && job?.status === "failed")) && (
                    <>
                      <h2>
                        <ScanLine />
                        Plan de recunoaștere
                      </h2>
                      {local ? (
                        <article>
                          <b>Windows OCR · {pages(job)}</b>
                          <p>
                            Procesare pe acest calculator, fără transfer extern
                            și fără cost API. Verifică fiecare propunere înainte
                            de confirmare.
                          </p>
                        </article>
                      ) : (
                        plan?.items.map((item, i) => (
                          <article key={i}>
                            <b>
                              Pagini · {item.pages.join(", ")} —{" "}
                              {item.model ?? "Local"}
                            </b>
                            <p>
                              {item.reasons
                                .map((r) => reasons[r] ?? r)
                                .join(" · ")}
                            </p>
                            Intrare · Se calculează la cerere
                            <br />
                            Limită răspuns · {fmt(item.max_output_tokens)}{" "}
                            tokeni
                          </article>
                        ))
                      )}
                      <button
                        className="primary"
                        disabled={!!busy || !enabled}
                        onClick={() =>
                          run("Se pornește…", async () => {
                            const config = await configure();
                            if (
                              !modeAllowed(config, job.mode) ||
                              job.mode === "private"
                            )
                              throw Error(blocked);
                            await show(
                              await api.recognize(job.id, job.revision, signal),
                            );
                          })
                        }
                      >
                        {job.status === "failed"
                          ? "Reîncearcă OCR"
                          : "Începe recunoașterea"}{" "}
                        <ArrowRight />
                      </button>
                    </>
                  )}
              </>
            ) : (
              <>
                {choices.length > 1 && (
                  <div
                    className="modePicker"
                    role="group"
                    aria-label="Mod de import"
                  >
                    {choices.map(([id, title, Icon]) => (
                      <button
                        key={id}
                        disabled={!enabled || !!busy}
                        aria-pressed={mode === id}
                        onClick={() => {
                          setMode(id);
                          setError("");
                        }}
                      >
                        <Icon />
                        {title}
                      </button>
                    ))}
                  </div>
                )}
                {ai && settings && (
                  <Access settings={settings} choice={choice} busy={!!busy} />
                )}
                <div className={"zone " + (drag ? "drag" : "")}>
                  <div className="paper">
                    <FileText />
                    <strong>PDF</strong>
                  </div>
                  <h2>Trage PDF-ul aici</h2>
                  <p>
                    {settings &&
                      "PDF · max. " +
                        settings.max_bytes / 1048576 +
                        " MiB · " +
                        settings.max_pages +
                        " pagini"}
                  </p>
                  <input
                    hidden
                    type="file"
                    accept="application/pdf,.pdf"
                    ref={input}
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) select(f);
                      e.target.value = "";
                    }}
                  />
                  <button
                    disabled={!enabled || !!busy}
                    className="primary"
                    onClick={() => input.current?.click()}
                  >
                    <Upload />
                    Alege PDF
                  </button>
                </div>
                {ai ? (
                  <p className="localHint">
                    PDF-ul se păstrează pe acest calculator. Alegi paginile și
                    aprobi trimiterea înainte de orice analiză OpenAI.
                  </p>
                ) : local ? (
                  <p className="localHint">
                    Alege un PDF autorizat. Documentul și citirile se păstrează
                    în baza de date de pe acest calculator.
                  </p>
                ) : (
                  <div className="sample">
                    <FileText />
                    <div>
                      <b>Document demonstrativ</b>
                      <small>{sample}</small>
                    </div>
                    <button
                      disabled={!enabled || !!busy}
                      onClick={() => select()}
                    >
                      Folosește PDF-ul de test
                      <ArrowRight />
                    </button>
                  </div>
                )}
              </>
            )}
            {busy && (
              <p role="status">
                <LoaderCircle />
                {busy}
              </p>
            )}
            {error && (
              <div role="alert">
                {error}
                {(source || !enabled) && (ai || job?.status !== "failed") && (
                  <button onClick={restore}>Reia citirea</button>
                )}
              </div>
            )}
          </section>
          <Budget snapshot={budget} privateMode={settings?.mode === "private"}>
            {ai && <Consumption job={job} />}
          </Budget>
        </div>
        <footer>
          <ShieldCheck />
          <div>
            {ai ? (
              <b>OpenAI · cost API posibil.</b>
            ) : local ? (
              <b>OCR local · fără apeluri AI</b>
            ) : (
              <>
                <b>Simulare locală</b> · Doar PDF-ul de test este acceptat.
              </>
            )}{" "}
            Pentru a redeschide importul salvat local, alege din nou același
            PDF.
          </div>
        </footer>
      </main>
    </>
  );
}
// Un link nou lipit în aceeași filă schimbă doar fragmentul. Redeschidem
// aplicația pentru a nu păstra sesiunea sau importul vechi.
window.addEventListener("hashchange", () => {
  if (new URLSearchParams(location.hash.slice(1)).get("session"))
    location.reload();
});
const session = new URLSearchParams(location.hash.slice(1)).get("session");
if (session) {
  history.replaceState(null, "", location.pathname);
  sessionStorage.setItem("toyota.session", session);
  sessionStorage.removeItem(key);
  sessionStorage.removeItem("toyota.openaiModel");
}
if (location.pathname === "/") history.replaceState(null, "", "/toyota/import");
createRoot(document.getElementById("root")!).render(<App />);
