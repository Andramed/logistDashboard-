import { count, Receipt } from "./Summary";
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
} from "lucide-react";
import { api, ToyotaError, waitForReview } from "./api/toyota";
import type { Job, Settings, Plan, Snapshot } from "./api/contract";
import { Budget, fmt } from "./Budget";
import "./style.css";

const sample = "Toyota-DEMO.pdf";
const key = "toyota.demo";
type Source = { local?: boolean; name: string; size: number; id: string };
function allowed(s: Settings) {
  return (
    s.mode === "demo" && s.external_processing === false && !s.may_incur_cost
  );
}
const blocked =
  "Import blocat. Verifică modul de lucru și dezactivează procesarea externă.";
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
  return (
    <>
      <h2>
        <FileCheck2 />
        {count(orders.length)} · {pages(job)}
      </h2>
      {!!job.draft?.unassigned_pages.length && (
        <p className="pendingPages">
          Pagini neatribuite · {job.draft.unassigned_pages.join(", ")}. Verifică
          originalul și atribuie paginile manual dacă este cazul.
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
              Fișa {i + 1} · {order.order_ref || "Nespecificat"}
            </b>
            <div className="fields">
              {Object.entries({
                Camion:
                  job.mode === "local_review"
                    ? order.truck
                    : op?.fleet_number || order.truck,
                Linie: op?.line_number || order.route,
                Remorcă:
                  op?.tour_trailer || op?.current_trailer || order.trailer,
                Pagini: order.pages.join(", "),
              }).map(([k, v]) => (
                <div key={k}>
                  <small>{k}</small>
                  {v || "Nespecificat"}
                </div>
              ))}
            </div>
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
  const [local, setLocal] = useState(false);
  const [settings, setSettings] = useState<Settings>();
  const [budget, setBudget] = useState<Snapshot | null>();
  const [source, setSource] = useState<Source>();
  const [job, setJob] = useState<Job>();
  const [plan, setPlan] = useState<Plan>();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [drag, setDrag] = useState(false);
  const [time, setTime] = useState(new Date());
  const input = useRef<HTMLInputElement>(null);
  const lock = useRef(false);
  const life = useRef(new AbortController());
  const signal = life.current.signal;
  const enabled = settings && allowed(settings);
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
    if (!allowed(s)) throw Error(blocked);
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
  async function show(j: Job) {
    if (j.mode !== "demo" && j.mode !== "local_review") throw Error(blocked);
    setLocal(j.mode === "local_review");
    setJob(j);
    if (j.status === "uploaded") {
      const p = await api.plan(j.id, signal);
      if (p.external_call) throw Error(blocked);
      setPlan(p);
    } else if (j.status === "processing") {
      setBusy(
        j.mode === "local_review"
          ? "Windows citește paginile…"
          : "Recunoaștere simulată…",
      );
      await show(await waitForReview(api, j, signal));
    } else if (j.status === "failed")
      throw Error(
        failures[j.error_code ?? ""] ??
          "Recunoașterea a eșuat. " + (j.error_code ?? ""),
      );
    else void refresh();
  }
  function restore() {
    void run("Verificare…", async () => {
      await configure();
      const saved = sessionStorage.getItem(key);
      if (saved) {
        const src: Source = JSON.parse(saved);
        setSource(src);
        setLocal(!!src.local);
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
            src.local
              ? "Importul lipsește din baza locală. Alege din nou PDF-ul."
              : "Importul anterior lipsește din baza locală. Alege din nou PDF-ul de test.",
          );
          return;
        }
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
    if (!enabled || source) return;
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
      if (local && !s.local_ocr) throw Error(blocked);
      const j = local
        ? await api.uploadLocal(pdf, signal)
        : await api.uploadDemo(pdf, signal);
      if (j.mode !== (local ? "local_review" : "demo")) throw Error(blocked);
      const src = { local, name: pdf.name, size: pdf.size, id: j.id };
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
  const [review, setReview] = useState(false);
  if (review && job?.status === "review" && job.draft && job.extraction)
    return (
      <Suspense fallback={<main>Se deschide fișa…</main>}>
        <Review job={job} saved={setJob} back={() => setReview(false)} />
      </Suspense>
    );
  const done = job?.status === "review" || job?.status === "confirmed";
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
      <main>
        <div className="title">
          <h1>
            Toyota <em>/</em> Import OCR
          </h1>
          <label>
            {local ? <ShieldCheck /> : <FlaskConical />}
            {settings && !enabled
              ? "Mod blocat"
              : local
                ? "OCR local · Windows"
                : "Demo · date fictive"}
          </label>
        </div>
        <p>Importă documentele de transport și verifică fișele extrase.</p>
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
                    aria-label={local ? "Închide importul" : "Elimină fișierul"}
                    title="Închide importul. Datele rămân salvate local."
                    onClick={() => {
                      sessionStorage.removeItem(key);
                      setSource(undefined);
                      setJob(undefined);
                      setPlan(undefined);
                      setError("");
                    }}
                  >
                    <X />
                  </button>
                </div>
                {job?.status === "confirmed" ? (
                  <Receipt job={job} />
                ) : (
                  done && <Results job={job} />
                )}
                {job?.status === "review" && (
                  <button className="primary" onClick={() => setReview(true)}>
                    Verifică fișele <ArrowRight />
                  </button>
                )}
                {((job?.status === "uploaded" && plan && !error) ||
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
                          Procesare pe acest calculator, fără transfer extern și
                          fără cost API. Verifică fiecare propunere înainte de
                          confirmare.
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
                          Limită răspuns · {fmt(item.max_output_tokens)} tokeni
                        </article>
                      ))
                    )}
                    <button
                      className="primary"
                      disabled={!!busy || !enabled}
                      onClick={() =>
                        run("Se pornește…", async () => {
                          const config = await configure();
                          if (local && !config.local_ocr) throw Error(blocked);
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
                {settings?.local_ocr && (
                  <div
                    className="modePicker"
                    role="group"
                    aria-label="Mod de import"
                  >
                    <button
                      disabled={!enabled || !!busy}
                      aria-pressed={!local}
                      onClick={() => {
                        setLocal(false);
                        setError("");
                      }}
                    >
                      <FlaskConical />
                      Demo
                    </button>
                    <button
                      disabled={!enabled || !!busy}
                      aria-pressed={local}
                      onClick={() => {
                        setLocal(true);
                        setError("");
                      }}
                    >
                      <ScanLine />
                      OCR local
                    </button>
                  </div>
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
                {local ? (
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
                {(source || !enabled) && job?.status !== "failed" && (
                  <button onClick={restore}>Reia citirea</button>
                )}
              </div>
            )}
          </section>
          <Budget snapshot={budget} />
        </div>
        <footer>
          <ShieldCheck />
          <div>
            {local ? (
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
if (location.pathname === "/") history.replaceState(null, "", "/toyota/import");
createRoot(document.getElementById("root")!).render(<App />);
