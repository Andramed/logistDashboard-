import { useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  AlertTriangle,
  ShieldCheck,
} from "lucide-react";
import {
  analyzedPages,
  api,
  modeAllowed,
  modeName,
  ToyotaError,
} from "./api/toyota";
import type { Job, Draft, Issue } from "./api/contract";
import "./summary.css";

const labels = { include: "Inclus", exclude: "Exclus", pending: "De decis" };
export function count(n: number) {
  return (
    n +
    (n === 1
      ? " order"
      : n % 100 >= 20 || (n > 0 && n % 100 === 0)
        ? " de ordere"
        : " ordere")
  );
}

type Props = {
  job: Job;
  draft: Draft;
  checked: number[];
  dirty: boolean;
  origins: number[][];
  edit: (i?: number, path?: string) => void;
  saved: (j: Job) => void;
  conflict: (j: Job) => void;
};

export function Summary({
  job,
  draft,
  checked,
  dirty,
  origins,
  edit,
  saved,
  conflict,
}: Props) {
  const [accepted, accept] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, report] = useState("");
  const running = useRef(false);
  const { orders, unassigned_pages, unassigned_notes } = draft;
  const included = orders.filter((d) => d.decision === "include").length;
  const excluded = orders.filter((d) => d.decision === "exclude").length;
  const pending = orders.length - included - excluded;
  const analyzed = analyzedPages(job).size;
  // Server issues refer only to the last saved order indices.
  const issues = dirty ? [] : job.issues;
  const blocks = issues.filter((x) => x.level === "block");
  const warnings = issues.filter((x) => x.level === "review");
  const ready =
    !dirty &&
    job.mode !== "openai_test" &&
    job.status === "review" &&
    included > 0 &&
    !pending &&
    !blocks.length &&
    orders.every((_, i) => checked.includes(i)) &&
    (!warnings.length || accepted);
  async function submit() {
    if (!ready || running.current) return;
    running.current = true;
    setBusy(true);
    report("");
    try {
      const settings = await api.settings();
      if (!modeAllowed(settings, job.mode))
        throw Error("Verifică disponibilitatea serverului local.");
      const result = await api.confirm(job.id, {
        revision: job.revision,
        checked_orders: [...checked].sort((a, b) => a - b),
        accept_warnings: accepted,
      });
      if (
        result.id !== job.id ||
        result.mode !== job.mode ||
        result.status !== "confirmed" ||
        result.saved_ids.length !== included
      )
        throw Error(
          "Răspuns neașteptat. Reîncarcă pagina pentru a verifica starea.",
        );
      saved(result);
    } catch (e) {
      if (e instanceof ToyotaError && e.status === 409) {
        try {
          const remote = await api.job(job.id);
          if (remote.status === "confirmed") saved(remote);
          else conflict(remote);
        } catch {
          report(
            "Conflict de revizie. Reîncarcă pentru a verifica ultima versiune.",
          );
        }
      } else
        report(
          e instanceof TypeError
            ? "Conexiune întreruptă. Reîncarcă pentru a verifica rezultatul sau repetă aceeași cerere."
            : e instanceof Error
              ? e.message
              : "Confirmarea a eșuat.",
        );
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  function issue(x: Issue, k: number) {
    const match = x.path.match(/^\/(extraction\/)?orders\/(\d+)(?:\/(.*))?$/);
    const idx = match
      ? match[1]
        ? origins.findIndex((list) => list.includes(Number(match[2])))
        : Number(match[2])
      : 0;
    const i = orders[idx] ? idx : 0;
    return (
      <button
        key={k}
        className="notice"
        disabled={busy}
        onClick={() => edit(i, match?.[3] ?? "decision")}
      >
        <span>
          {match ? "Orderul " + (i + 1) + " · " : ""}
          {x.message}
        </span>
        <ArrowRight />
      </button>
    );
  }
  return (
    <main className="summary">
      <div className="summaryHead">
        <button disabled={busy} onClick={() => edit()}>
          <ArrowLeft /> Înapoi la verificare
        </button>
        <label>{modeName(job.mode)}</label>
      </div>
      <h1>Rezumat import Toyota</h1>
      <p>
        {job.page_count} {job.page_count === 1 ? "pagină" : "pagini"} ·{" "}
        {count(orders.length)} · Decizii verificate · {checked.length} din{" "}
        {orders.length}
      </p>
      {job.mode === "private" && analyzed < job.page_count && (
        <p className="pendingPages">
          OpenAI a analizat {analyzed} din {job.page_count} pagini. Verifică
          restul în original sau revino la import și analizează alte pagini.
          După confirmare nu mai poți adăuga pagini la acest import.
        </p>
      )}
      <div className="totals">
        {Object.entries({
          Incluse: included,
          Excluse: excluded,
          "De decis": pending,
          "Pagini neatribuite": unassigned_pages.length,
          Avertismente: dirty ? "—" : warnings.length,
        }).map(([name, value]) => (
          <div key={name}>
            <strong>{value}</strong>
            {name}
          </div>
        ))}
      </div>
      <div className="summaryGrid">
        <section>
          <h2>Decizii pentru ordere</h2>
          {orders.map((d, i) => (
            <button
              disabled={busy}
              key={i}
              className="orderRow"
              onClick={() => edit(i)}
            >
              <div>
                <b>
                  {i + 1} · {d.truck || "Nespecificat"}
                </b>
                <small>
                  {d.route || "Fără linie"} · pag. {d.pages.join(", ")}
                </small>
              </div>
              <div>
                {labels[d.decision]}
                <small>
                  {checked.includes(i) ? "Verificat" : "De verificat"}
                </small>
              </div>
              <ArrowRight />
            </button>
          ))}
          {!!unassigned_pages.length && (
            <p>Pagini neatribuite · {unassigned_pages.join(", ")}</p>
          )}
          {unassigned_notes.map((v, i) => (
            <p key={i}>Notă neatribuită · {v || "Ilizibilă"}</p>
          ))}
        </section>
        <section>
          <h2>
            <ShieldCheck />
            Verificări înainte de import
          </h2>
          {dirty && (
            <p role="alert">Salvează ciorna pentru a actualiza validările.</p>
          )}
          {!included && <p>Include cel puțin un order.</p>}
          {pending > 0 && (
            <p>Alege Include sau Exclude pentru fiecare order.</p>
          )}
          {checked.length !== orders.length && (
            <p>Verifică fiecare decizie, inclusiv orderele excluse.</p>
          )}
          {!!blocks.length && (
            <>
              <h3>Erori de corectat · {blocks.length}</h3>
              {blocks.map(issue)}
            </>
          )}
          {!!warnings.length && (
            <>
              <h3>
                <AlertTriangle /> Avertismente · {warnings.length}
              </h3>
              {warnings.map(issue)}
              <label className="consent">
                <input
                  type="checkbox"
                  disabled={busy}
                  checked={accepted}
                  onChange={(e) => accept(e.target.checked)}
                />
                Am consultat documentul original și accept avertismentele
                acestei revizii.
              </label>
            </>
          )}
          {error && <p role="alert">{error}</p>}
          <button
            className="primary"
            disabled={!ready || busy}
            onClick={submit}
          >
            <CheckCircle2 />
            {busy ? "Se confirmă…" : "Confirmă importul · " + count(included)}
          </button>
          <small>
            {job.mode === "demo"
              ? "Simulare locală. Nu se creează ordere reale sau alerte."
              : "Se salvează doar orderele incluse, pe acest calculator. Fără alerte."}
          </small>
        </section>
      </div>
    </main>
  );
}

export function Receipt({ job }: { job: Job }) {
  return (
    <div className="receipt" role="status">
      <h2>
        <CheckCircle2 />
        {job.mode === "demo" ? "Simulare finalizată" : "Import local confirmat"}
      </h2>
      <p>
        {count(job.saved_ids.length)}{" "}
        {job.saved_ids.length === 1 ? "inclus" : "incluse"} ·{" "}
        {job.mode === "demo" ? "doar în Demo" : "salvare locală"}
      </p>
      {job.saved_ids.map((id) => (
        <code key={id}>{id}</code>
      ))}
    </div>
  );
}
