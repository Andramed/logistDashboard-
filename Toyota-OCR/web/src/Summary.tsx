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
import {
  DkvReceipt,
  deliveryTime,
  hasDkvWarning,
  isDkvLine,
  reviewIssues,
  useDkvPoints,
} from "./DkvPoints";
import { reviewStatus } from "./reviewModel";
import {
  CompactFields,
  CompactHeadings,
  compactOrderLabel,
} from "./CompactFields";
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
  dkv: ReturnType<typeof useDkvPoints>;
  draft: Draft;
  checked: number[];
  dirty: boolean;
  origins: number[][];
  edit: (i?: number, path?: string) => void;
  saved: (j: Job) => void;
  conflict: (j: Job) => void;
  backToList?: () => void;
  morePages?: () => void;
};

export function Summary({
  job,
  dkv,
  draft,
  checked,
  dirty,
  origins,
  edit,
  saved,
  conflict,
  backToList,
  morePages,
}: Props) {
  const [accepted, accept] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, report] = useState("");
  const running = useRef(false);
  const { orders, unassigned_pages, unassigned_notes } = draft;
  const quick = job.mode === "private";
  const points = dkv.data?.items;
  const checkPoints =
    quick &&
    !dirty &&
    job.operations.some(
      (o) =>
        isDkvLine(o.line_number) &&
        orders[o.order_index]?.decision === "include",
    );
  const decided = orders.filter((_, i) => !quick || checked.includes(i));
  const included = decided.filter((d) => d.decision === "include").length;
  const excluded = decided.filter((d) => d.decision === "exclude").length;
  const pending = orders.length - included - excluded;
  const processed = analyzedPages(job);
  const analyzed = processed.size;
  // Server issues refer only to the last saved order indices.
  const issues = dirty ? [] : reviewIssues(job, points);
  const blocks = issues.filter((x) => x.level === "block");
  const warnings = issues.filter((x) => x.level === "review");
  // Toate citirile manuale generează același avertisment. Un singur
  // link pe order deschide dovezile, fără a elimina acordul explicit.
  const comparisons = new Map<number, number>();
  const notices = warnings.filter((x) => {
    if (!quick || x.code !== "CHECK_SOURCE") return true;
    const match = x.path.match(/^\/extraction\/orders\/(\d+)\//);
    if (!match) return true;
    const i = origins.findIndex((list) => list.includes(Number(match[1])));
    if (i < 0) return true;
    comparisons.set(i, (comparisons.get(i) ?? 0) + 1);
    return false;
  });
  const sourceCount = warnings.length - notices.length;
  const onlySources = sourceCount > 0 && notices.length === 0;
  const ready =
    !dirty &&
    job.mode !== "openai_test" &&
    job.status === "review" &&
    (!quick || analyzed === job.page_count) &&
    included > 0 &&
    (!checkPoints || !!points) &&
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
      if (checkPoints && points) {
        const latest = await api.dkvPoints(job.id);
        if (latest.revision !== job.revision) {
          const remote = await api.job(job.id);
          if (remote.status === "confirmed") saved(remote);
          else conflict(remote);
          return;
        }
        if (
          latest.items.length !== points.length ||
          latest.items.some(
            (item, i) =>
              orders[item.order_index]?.decision === "include" &&
              (item.reference_version !== points[i]?.reference_version ||
                item.status !== points[i]?.status),
          )
        ) {
          dkv.update(latest);
          accept(false);
          report(
            "Referința DKV s-a schimbat. Verifică din nou punctele înainte de confirmare.",
          );
          return;
        }
      }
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
        onClick={() =>
          edit(
            i,
            quick && x.path.startsWith("/unassigned_")
              ? "pages"
              : (match?.[3] ?? "decision"),
          )
        }
      >
        <span>
          {match ? "Orderul " + (i + 1) + " · " : ""}
          {quick && x.code === "PENDING"
            ? "Acceptă sau ignoră orderul."
            : x.message}
        </span>
        <ArrowRight />
      </button>
    );
  }
  return (
    <main className="summary">
      <div className="summaryHead">
        <button disabled={busy} onClick={backToList ?? (() => edit())}>
          <ArrowLeft />{" "}
          {backToList ? "Înapoi la listă" : "Înapoi la verificare"}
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
        <div className="pendingPages">
          OpenAI a analizat {analyzed} din {job.page_count} pagini. Confirmarea
          este blocată până la procesarea tuturor paginilor.
          {unassigned_pages.some((p) => !processed.has(p)) && morePages ? (
            <button disabled={busy || dirty} onClick={morePages}>
              Analizează alte pagini
            </button>
          ) : (
            " Verifică în detalii asocierea manuală a paginilor neanalizate."
          )}
        </div>
      )}
      <div className="totals">
        {Object.entries({
          [quick ? "Acceptate" : "Incluse"]: included,
          [quick ? "Ignorate" : "Excluse"]: excluded,
          [quick ? "De verificat" : "De decis"]: pending,
          "Pagini neatribuite": unassigned_pages.length,
          [onlySources ? "Citiri de comparat" : "Avertismente"]: dirty
            ? "—"
            : onlySources
              ? sourceCount
              : notices.length,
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
                {quick && !dirty && d.decision === "include" && (
                  <small>
                    {job.operations
                      .find((op) => op.order_index === i)
                      ?.trailers.map((t) => t.label + " · " + (t.number || "—"))
                      .join(" / ") || "Remorcă · " + (d.trailer || "—")}
                  </small>
                )}
                {!dirty &&
                  d.decision === "include" &&
                  points
                    ?.filter((item) => item.order_index === i)
                    .map((item) => (
                      <small key={i}>
                        {item.family} ·{" "}
                        {item.task === "dostavka" && "Livrare · "}
                        {item.points
                          .map((v) => v.site || "Neclar")
                          .join(" → ") || "Lipsă"}
                        {item.task === "dostavka" &&
                          " · " + deliveryTime(job, item)}
                        {item.eligible &&
                          item.status === "unconfigured" &&
                          " · Prima referință la confirmare"}
                      </small>
                    ))}
              </div>
              <div>
                {quick ? (
                  reviewStatus(d.decision, checked.includes(i))
                ) : (
                  <>
                    {labels[d.decision]}
                    <small>
                      {checked.includes(i) ? "Verificat" : "De verificat"}
                    </small>
                  </>
                )}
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
          {!included && (
            <p>
              {quick
                ? "Acceptă cel puțin un order."
                : "Include cel puțin un order."}
            </p>
          )}
          {pending > 0 && (
            <p>
              {job.mode === "private"
                ? "Acceptă sau ignoră fiecare order înainte de confirmare."
                : "Alege Include sau Exclude pentru fiecare order."}
            </p>
          )}
          {!quick && checked.length !== orders.length && (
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
              {!!notices.length && (
                <>
                  <h3>
                    <AlertTriangle /> Avertismente · {notices.length}
                  </h3>
                  {notices.map(issue)}
                </>
              )}
              {comparisons.size > 0 && (
                <>
                  <h3>Citiri de comparat · {sourceCount}</h3>
                  <p>
                    Verifică în original câmpurile scrise de mână, mixte sau
                    neclare.
                  </p>
                </>
              )}
              {Array.from(comparisons, ([i, n]) => (
                <button
                  key={"source-" + i}
                  className="notice"
                  disabled={busy}
                  onClick={() => edit(i, "readings")}
                >
                  <span>
                    Orderul {i + 1} · {n}{" "}
                    {n === 1 ? "citire de verificat" : "citiri de verificat"}
                  </span>
                  <ArrowRight />
                </button>
              ))}
              <label className="consent">
                <input
                  type="checkbox"
                  disabled={busy || (checkPoints && !points)}
                  checked={accepted}
                  onChange={(e) => accept(e.target.checked)}
                />
                {onlySources
                  ? "Am consultat originalul și accept citirile verificate."
                  : "Am consultat documentul original și accept avertismentele acestei revizii."}
              </label>
            </>
          )}
          {error && <p role="alert">{error}</p>}
          {quick && included > 0 && (
            <p>
              Verifică linia, camionul și remorcile. La confirmare, catalogul
              local reține identificatorii compleți din orderele acceptate.
              Asocierile existente cu alte linii se păstrează. PDF-ul Demo este
              exclus.
            </p>
          )}
          {checkPoints &&
            !points &&
            (dkv.failure ?? <p>Se verifică punctele DKV…</p>)}
          {!dirty &&
            points?.some(
              (item) =>
                orders[item.order_index]?.decision === "include" &&
                hasDkvWarning(item),
            ) && (
              <p>
                Confirmarea păstrează observațiile clare. Referințele DKV
                existente rămân neschimbate.
              </p>
            )}
          <button
            className="primary"
            disabled={!ready || busy}
            onClick={(e) => {
              if (e.detail < 2) void submit();
            }}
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

function ReceiptWarnings({ issues }: { issues: Issue[] }) {
  // Un singur mesaj pentru citirile care au cerut aceeași verificare.
  const messages = new Map<string, number>();
  for (const issue of issues) {
    messages.set(issue.message, (messages.get(issue.message) ?? 0) + 1);
  }
  return Array.from(messages, ([message, n]) => (
    <small className="compactWarning" key={message}>
      {message}
      {n > 1 && " (×" + n + ")"}
    </small>
  ));
}

function ConfirmedOrders({ job }: { job: Job }) {
  const dkv = useDkvPoints(job);
  const draft = job.draft;
  const rows =
    draft?.orders
      .map((order, index) => ({ order, index, issues: [] as Issue[] }))
      .filter(({ order }) => order.decision === "include") ?? [];
  if (!rows.length || rows.length !== job.saved_ids.length)
    return <p role="alert">Lista orderelor confirmate nu este disponibilă.</p>;

  // Indicii din ciornă rămân cei inițiali, inclusiv după excluderi.
  // O citire din original poate aparține mai multor ordere separate.
  const general: Issue[] = [];
  for (const issue of job.issues) {
    const match = issue.path.match(/^\/(extraction\/)?orders\/(\d+)(?:\/|$)/);
    if (!match) {
      general.push(issue);
      continue;
    }
    const source = Number(match[2]);
    for (const row of rows) {
      const matches = match[1]
        ? (draft?.source_orders?.[row.index] ?? [row.index]).includes(source)
        : row.index === source;
      if (matches) row.issues.push(issue);
    }
  }

  return (
    <>
      <section className="compactList" aria-label="Ordere confirmate">
        <div className="compactColumns compactHeaders" aria-hidden="true">
          <CompactHeadings />
          <span>Avertismente la confirmare</span>
        </div>
        {rows.map(({ order, index, issues }) => {
          const op = job.operations.find((o) => o.order_index === index);
          const comparison = dkv.data?.items.find(
            (item) => item.order_index === index,
          );
          return (
            <article
              className="compactColumns compactRow"
              key={index}
              aria-label={compactOrderLabel(order, op?.line_number)}
            >
              <CompactFields
                order={order}
                op={op}
                comparison={comparison}
                showPages
              />
              <div className="compactChecks">
                {issues.length ? (
                  <ReceiptWarnings issues={issues} />
                ) : (
                  <small>Fără avertismente</small>
                )}
              </div>
            </article>
          );
        })}
      </section>
      <ReceiptWarnings issues={general} />
      <DkvReceipt job={job} dkv={dkv} />
    </>
  );
}

export function Receipt({ job }: { job: Job }) {
  return (
    <div
      className={job.mode === "private" ? "receipt compact" : "receipt"}
      role="status"
    >
      <h2>
        <CheckCircle2 />
        {job.mode === "demo" ? "Simulare finalizată" : "Import local confirmat"}
      </h2>
      <p>
        {count(job.saved_ids.length)}{" "}
        {job.saved_ids.length === 1 ? "inclus" : "incluse"} ·{" "}
        {job.mode === "demo" ? "doar în Demo" : "salvare locală"}
      </p>
      {job.mode === "private" ? (
        <ConfirmedOrders key={job.id} job={job} />
      ) : (
        job.saved_ids.map((id) => <code key={id}>{id}</code>)
      )}
    </div>
  );
}
