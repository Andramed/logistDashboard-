import { count, Summary } from "./Summary";
import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Save, Check } from "lucide-react";
import type { Job, OrderDraft } from "./api/contract";
import {
  analyzedPages,
  api,
  modeAllowed,
  modeName,
  ToyotaError,
} from "./api/toyota";
import { Scan } from "./Scan";
import { Dispatch } from "./Dispatch";
import { Editor } from "./Editor";
import { InitialReadings } from "./InitialReadings";
import {
  evidence,
  isCorner,
  merge,
  uncertain,
  differences,
  when,
  tasks,
  trailer,
} from "./reviewModel";
import "./review.css";

const filters = {
  all: "Toate",
  pending: "De decis",
  include: "Incluse",
  exclude: "Excluse",
  issues: "De verificat",
  check: "Etapă de verificat",
};
const warning = "Ai modificări nesalvate. Renunți la ele?";
export default function Review({
  job,
  saved,
  back,
}: {
  job: Job;
  saved: (j: Job) => void;
  back: () => void;
}) {
  const [draft, setDraft] = useState(job.draft!);
  const [index, pick] = useState(0),
    [page, go] = useState(job.draft!.orders[0]?.pages[0] || 1);
  const [filter, filterBy] = useState("all"),
    [tab, show] = useState("Date");
  const [checked, verify] = useState<number[]>([]);
  const [summary, toggle] = useState(false);
  const [conflict, compare] = useState<Job>();
  useEffect(() => {
    if (conflict)
      document
        .getElementById("review-notices")
        ?.scrollIntoView({ block: "center" });
  }, [conflict]);
  const [busy, lock] = useState(false),
    [message, notify] = useState("");
  const [structure, remap] = useState(false);
  const signal = useRef(new AbortController());
  const last = useRef<HTMLInputElement | HTMLSelectElement | null>(null);
  const orders = draft.orders,
    o = orders[index];
  const source = job.extraction!.orders;
  const mapKey = "toyota.origins." + job.id + ".";
  const [origins, link] = useState<number[][]>(
    () =>
      draft.source_orders ??
      JSON.parse(sessionStorage.getItem(mapKey + job.revision) ?? "null") ??
      orders.map((_, i) => [i]),
  );
  const dirty =
    structure || JSON.stringify(job.draft) !== JSON.stringify(draft);
  const opAt = (i: number) =>
    structure ? undefined : job.operations.find((x) => x.order_index === i);
  const issues = (i: number) =>
    structure
      ? []
      : job.issues.filter(
          (x) =>
            x.path.startsWith("/orders/" + i + "/") ||
            x.path === "/orders/" + i ||
            origins[i].some((k) =>
              x.path.startsWith("/extraction/orders/" + k + "/"),
            ),
        );
  const needs = (i: number) =>
    !checked.includes(i) || issues(i).some((x) => x.level === "block");
  const matches = (i: number) =>
    filter === "all" ||
    filter === orders[i].decision ||
    (filter === "issues" && needs(i)) ||
    (filter === "check" && opAt(i)?.stages.some((s) => s.needs_stage_check));
  const visible = orders.map((_, i) => i).filter(matches);
  const removed = orders.some(
    (d, i) =>
      (opAt(i)?.priority_source === "corner" ||
        (structure &&
          origins[i].some((k) => source[k]?.actions.some(isCorner)))) &&
      !d.actions.some(isCorner),
  );
  useEffect(() => () => signal.current.abort(), []);
  useEffect(() => {
    function warn(e: BeforeUnloadEvent) {
      e.preventDefault();
      e.returnValue = true;
    }
    if (dirty) window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  function choose(i: number) {
    document.querySelector(".review .form")?.scrollTo(0, 0);
    pick(i);
    go(orders[i].pages[0] || 1);
    last.current = null;
    toggle(false);
  }
  function change(edit: (d: OrderDraft) => void) {
    const copy = structuredClone(draft);
    edit(copy.orders[index]);
    setDraft(copy);
    verify(checked.filter((i) => i !== index));
    notify("");
  }
  function withPages(items: OrderDraft[]) {
    const assigned = new Set(items.flatMap((item) => item.pages));
    const unassigned_pages = Array.from(
      { length: job.page_count },
      (_, i) => i + 1,
    ).filter((p) => !assigned.has(p));
    return { ...draft, orders: items, unassigned_pages };
  }
  function togglePage() {
    const items = structuredClone(orders);
    items[index].pages = o.pages.includes(page)
      ? o.pages.filter((p) => p !== page)
      : [...o.pages, page].sort((a, b) => a - b);
    setDraft(withPages(items));
    verify(checked.filter((i) => i !== index));
    notify("");
  }
  function reorganize(kind: string) {
    const items = structuredClone(orders),
      ids = structuredClone(origins);
    let target = index;
    const next = items[index + 1];
    if (kind === "Adaugă") {
      target = items.length ? index + 1 : 0;
      items.splice(target, 0, {
        decision: "pending",
        template: "UNKNOWN",
        actions: [],
        header_codes: [],
        pages: [page],
        truck: null,
        trailer: null,
        order_ref: null,
        route: null,
        stops: [],
        references: [],
        notes: [],
      });
      ids.splice(target, 0, []);
    } else if (kind === "Separă") {
      const copy = structuredClone(o);
      if (o.pages.length > 1) {
        const cut = Number(
          prompt(
            "Prima pagină a orderului separat · " + o.pages.join(", "),
            String(o.pages[1]),
          ),
        );
        const pos = o.pages.indexOf(cut);
        if (pos < 1) return;
        copy.pages = items[index].pages.splice(pos);
      }
      copy.decision = items[index].decision = "pending";
      items.splice(++target, 0, copy);
      ids.splice(target, 0, [...ids[index]]);
    } else if (kind === "Reunește") {
      items.splice(index, 2, merge(o, next));
      ids.splice(index, 2, [...ids[index], ...ids[index + 1]]);
    } else {
      target += kind === "Sus" ? -1 : 1;
      items.splice(target, 0, ...items.splice(index, 1));
      ids.splice(target, 0, ...ids.splice(index, 1));
    }
    const preview = items
      .map(
        (v, i) =>
          "Orderul " +
          (i + 1) +
          " · " +
          (v.truck || "—") +
          " · pag. " +
          v.pages.join(", "),
      )
      .join("\n");
    if (
      !confirm(
        kind +
          " · Previzualizare\n" +
          preview +
          "\nVerificările vor fi resetate. " +
          (kind === "Separă"
            ? "Datele sunt copiate. Corectează fiecare order."
            : kind === "Reunește"
              ? "Păstrăm identificatorii primului order și diferențele în observații."
              : ""),
      )
    )
      return;
    setDraft(withPages(items));
    link(ids);
    remap(true);
    verify([]);
    filterBy("all");
    pick(target);
    go(items[target].pages[0]);
    notify("");
  }
  async function save() {
    if (busy || conflict) return;
    lock(true);
    notify("");
    const s = signal.current.signal;
    try {
      const config = await api.settings(s);
      if (!modeAllowed(config, job.mode))
        throw Error("Verifică disponibilitatea modului local.");
      const payload = structuredClone(draft);
      payload.source_orders = origins;
      for (const item of payload.orders)
        item.truck = item.truck?.trim() || null;
      const result = await api.save(job.id, job.revision, payload, s);
      saved(result);
      setDraft(result.draft!);
      remap(false);
      sessionStorage.setItem(mapKey + result.revision, JSON.stringify(origins));
      notify("Ciornă salvată · revizia " + result.revision);
    } catch (e) {
      if (e instanceof ToyotaError && e.status === 409) {
        try {
          compare(await api.job(job.id, s));
        } catch {
          notify("Conflict. Reîncearcă pentru a citi versiunea serverului.");
        }
      } else notify(e instanceof Error ? e.message : "Salvarea a eșuat.");
    } finally {
      lock(false);
    }
  }
  function resolve(remote: Job, keep: boolean) {
    if (
      !confirm(
        keep
          ? "La următoarea salvare, întreaga ciornă de pe server va fi înlocuită cu cea locală. Continui?"
          : warning,
      )
    )
      return;
    saved(remote);
    if (!keep) {
      setDraft(remote.draft!);
      link(
        remote.draft!.source_orders ??
          JSON.parse(
            sessionStorage.getItem(mapKey + remote.revision) ?? "null",
          ) ??
          remote.draft!.orders.map((_, i) => [i]),
      );
      pick(0);
      go(1);
    }
    remap(keep);
    compare(undefined);
    verify([]);
    notify(
      keep
        ? "Ciornă locală păstrată. Salvarea va înlocui versiunea serverului."
        : "Versiune reîncărcată.",
    );
  }
  function card(i: number) {
    const d = orders[i],
      op = opAt(i);
    return (
      <button
        key={i}
        className="sheet"
        aria-pressed={i === index}
        onClick={() => choose(i)}
      >
        <b>
          {i + 1} · {d.truck || "Nespecificat"}{" "}
          {checked.includes(i) && <Check />}
        </b>
        <span>
          {d.route || "—"} · {trailer(d, op)}
        </span>
        {(d.decision === "include" ||
          (job.mode !== "demo" && d.decision === "pending")) &&
          op?.stages.map((s) => (
            <small key={s.action_index}>
              {d.decision === "pending" && "Propunere · "}
              {tasks[s.task]} · {when(s)} {s.destination}{" "}
              {s.needs_stage_check && "· Etapă de verificat"}
            </small>
          ))}
        <small>
          Pag. {d.pages.join(", ")} · {filters[d.decision]}{" "}
          {issues(i).length > 0 && "· ⚠ " + issues(i).length}{" "}
          {origins[i].some((k) => uncertain(source[k])) && " · OCR incert"}
        </small>
      </button>
    );
  }
  function edit(i = index, path = "decision") {
    choose(i);
    show("Date");
    filterBy("all");
    requestAnimationFrame(() => {
      const controls = document.querySelectorAll<HTMLElement>(
        ".review .form [data-field]",
      );
      const target =
        Array.from(controls).find((el) => el.dataset.field === path) ??
        Array.from(controls).find((el) =>
          el.dataset.field?.startsWith(path + "/"),
        ) ??
        controls[0];
      const details = target?.closest("details");
      if (details) details.open = true;
      const control =
        target?.querySelector<HTMLElement>("input,select") ?? target;
      control?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: "center" });
    });
  }
  if (summary)
    return (
      <Summary
        job={job}
        draft={draft}
        origins={origins}
        checked={checked}
        dirty={dirty}
        saved={saved}
        edit={edit}
        conflict={(remote) => {
          toggle(false);
          compare(remote);
        }}
      />
    );
  const analyzed = analyzedPages(job);
  const newBatches =
    job.mode === "private" &&
    job.openai_batches?.length !== conflict?.openai_batches?.length;
  const pages =
    job.mode === "private"
      ? Array.from({ length: job.page_count }, (_, i) => {
          const sent = analyzed.has(i + 1);
          return {
            page: i + 1,
            label: sent ? "Analizată de OpenAI" : "Neanalizată",
          };
        })
      : job.ocr_pages?.map((p) => ({
          page: p.page,
          label:
            p.status === "failed"
              ? "OCR nereușit"
              : p.template === "UNKNOWN"
                ? "Formular necunoscut"
                : p.template,
        }));
  const current = opAt(index);
  const original = o && evidence(source, origins[index]);
  function showPage(n: number) {
    go(n);
    show("Original");
  }
  const previous = job.draft!.orders[index];
  const changedTask =
    dirty &&
    o &&
    previous &&
    (o.route !== previous.route ||
      JSON.stringify(o.actions) !== JSON.stringify(previous.actions) ||
      JSON.stringify(o.stops) !== JSON.stringify(previous.stops));
  const pageIndex = pages && (
    <fieldset
      className="pageIndex"
      disabled={busy}
      data-field="unassigned_pages"
    >
      <b>Pagini neatribuite · {draft.unassigned_pages.length}</b>
      {!!draft.unassigned_pages.length && (
        <div className="tools unassigned">
          {draft.unassigned_pages.map((n) => (
            <button
              key={n}
              aria-label={"Pagina neatribuită " + n}
              aria-pressed={page === n}
              onClick={() => go(n)}
            >
              {n}
            </button>
          ))}
        </div>
      )}
      <select
        aria-label="Pagina sursă"
        value={page}
        onChange={(e) => go(Number(e.target.value))}
      >
        {pages.map((p) => (
          <option key={p.page} value={p.page}>
            Pag. {p.page} · {p.label}{" "}
            {draft.unassigned_pages.includes(p.page) ? "· neatribuită" : ""}
          </option>
        ))}
      </select>
      <div className="tools">
        {o && (
          <button
            disabled={o.pages.length === 1 && o.pages.includes(page)}
            onClick={togglePage}
          >
            {o.pages.includes(page)
              ? "Scoate din order"
              : "Adaugă la orderul " + (index + 1)}
          </button>
        )}
        <button onClick={() => reorganize("Adaugă")}>
          Order nou pe pag. {page}
        </button>
        <button className="mobile" onClick={() => show("Original")}>
          Vezi pagina
        </button>
      </div>
      {job.ocr_pages && (
        <details key={page}>
          <summary>
            Text citit · pag. {page} ·{" "}
            {job.ocr_pages[page - 1]?.languages.join(" + ").toUpperCase()}
          </summary>
          <pre>
            {job.ocr_pages[page - 1]?.text ||
              "Fără text recunoscut. Verifică originalul."}
          </pre>
        </details>
      )}
    </fieldset>
  );
  if (!o && !pages?.length)
    return (
      <main>
        <p>Nu există ordere de verificat.</p>
        <button onClick={back}>Înapoi la import</button>
      </main>
    );
  return (
    <main className="review" data-tab={tab}>
      <div className="tools top">
        <button
          disabled={busy}
          onClick={() => {
            if (!dirty || confirm(warning)) back();
          }}
        >
          <ArrowLeft /> Import
        </button>
        <h1>Verificare ordere</h1>
        <label>{modeName(job.mode)}</label>
        <span>
          {count(orders.length)} · {job.page_count}{" "}
          {job.page_count === 1 ? "pagină" : "pagini"} · {checked.length}{" "}
          {checked.length === 1 ? "verificat" : "verificate"}
        </span>
      </div>
      <div className="workspace">
        <section className="rail">
          {orders.length ? (
            <>
              <select
                aria-label="Filtrează orderele"
                value={filter}
                onChange={(e) => filterBy(e.target.value)}
              >
                {Object.entries(filters).map(([v, t]) => (
                  <option key={v} value={v}>
                    {t}
                  </option>
                ))}
              </select>
              <div className="cards">{visible.map(card)}</div>
              {!visible.length && <p>Niciun order în filtru.</p>}
              <select
                className="mobile"
                aria-label="Alege orderul"
                value={visible.includes(index) ? index : ""}
                onChange={(e) => choose(Number(e.target.value))}
              >
                <option disabled value="">
                  Alege orderul
                </option>
                {visible.map((i) => (
                  <option key={i} value={i}>
                    {i + 1} ·{" "}
                    {opAt(i)?.dkv_dispatch && opAt(i)?.line_number + " · "}
                    {orders[i].truck || "Nespecificat"}
                  </option>
                ))}
              </select>
            </>
          ) : (
            <div className="emptyOrders">
              <b>Verificare manuală</b>
              <p>Selectează pagina sursă și adaugă manual fiecare order.</p>
            </div>
          )}
          <div className="tools mobile">
            {["Original", "Date"].map((t) => (
              <button
                key={t}
                aria-pressed={tab === t}
                onClick={() => {
                  show(t);
                  if (t === "Date")
                    requestAnimationFrame(() => last.current?.focus());
                }}
              >
                {t}
              </button>
            ))}
          </div>
        </section>
        <Scan id={job.id} page={page} go={go} />
        <section
          className="form"
          onFocus={(e) => {
            if (
              e.target instanceof HTMLInputElement ||
              e.target instanceof HTMLSelectElement
            )
              last.current = e.target;
          }}
        >
          {o && current?.dkv_dispatch && (
            <Dispatch
              order={o}
              operation={current}
              edited={changedTask}
              original={original}
              showPage={showPage}
            />
          )}
          {job.mode === "private" && o ? (
            <details className="pageTools">
              <summary>
                Organizează paginile · {draft.unassigned_pages.length}{" "}
                neatribuite
              </summary>
              {pageIndex}
            </details>
          ) : (
            pageIndex
          )}
          {!o ? (
            <p>
              Nu am identificat ordere. Verifică originalul și creează manual un
              order.
            </p>
          ) : (
            <>
              <h2>
                Orderul {index + 1} · {o.truck || "Nespecificat"}
              </h2>
              <small>
                Pag. {o.pages.join(", ")} ·{" "}
                {checked.includes(index) ? "Verificat" : "De verificat"}
              </small>
              <fieldset disabled={busy}>
                {job.mode === "private" && (
                  <InitialReadings
                    key={index}
                    orders={origins[index]
                      .map((k) => source[k])
                      .filter(Boolean)}
                    go={showPage}
                  />
                )}
                {job.mode !== "private" && origins[index].length > 1 && (
                  <details>
                    <summary>Citiri înainte de reunire ▾</summary>
                    {origins[index].map((k, n) => (
                      <p key={n}>
                        {source[k]?.truck.raw} · {source[k]?.route.raw} ·{" "}
                        {source[k]?.trailer.raw} · {source[k]?.order_ref.raw}
                      </p>
                    ))}
                  </details>
                )}
                <Editor
                  key={
                    index + "-" + origins[index].join("-") + "-" + job.revision
                  }
                  order={o}
                  op={opAt(index)}
                  original={original}
                  change={change}
                  go={go}
                />
                <details>
                  <summary>Organizează orderele ▾</summary>
                  <div className="tools">
                    {["Adaugă", "Separă", "Reunește", "Sus", "Jos"].map((k) => (
                      <button
                        key={k}
                        disabled={
                          (k === "Sus" && !index) ||
                          (["Reunește", "Jos"].includes(k) &&
                            index === orders.length - 1)
                        }
                        onClick={() => reorganize(k)}
                      >
                        {k}
                      </button>
                    ))}
                  </div>
                </details>
              </fieldset>
              {issues(index).map((x, i) => (
                <p key={i}>⚠ {x.message}</p>
              ))}
            </>
          )}
        </section>
      </div>
      <div id="review-notices">
        {conflict && (
          <section role="alert">
            <b>Conflict de revizie · server {conflict.revision}</b>
            <pre>
              {differences(draft, conflict.draft).join("\n") ||
                "Conținut identic"}
            </pre>
            {conflict.status !== "review" && (
              <p>
                Importul a fost modificat în altă filă. Revino la import pentru
                a vedea starea actuală.
              </p>
            )}
            {conflict.status === "review" && (
              <div className="tools">
                {newBatches ? (
                  <p>
                    S-au procesat alte pagini în altă filă. Încarcă noua
                    versiune și verifică diferențele.
                  </p>
                ) : (
                  <button onClick={() => resolve(conflict, true)}>
                    Păstrează corecția locală
                  </button>
                )}
                <button onClick={() => resolve(conflict, false)}>
                  Încarcă versiunea serverului
                </button>
              </div>
            )}
          </section>
        )}
      </div>
      {o && (
        <div className="actions">
          {removed && (
            <p role="alert">
              Ultima notă din colț a fost eliminată. Programul de jos revine la
              verificare după salvare.
            </p>
          )}
          <div className="tools">
            <button
              className="primary"
              disabled={busy || !dirty || !!conflict}
              onClick={save}
            >
              <Save />
              Salvează ciorna
            </button>
            <button
              aria-pressed={checked.includes(index)}
              disabled={busy}
              onClick={() =>
                verify(
                  checked.includes(index)
                    ? checked.filter((k) => k !== index)
                    : [...checked, index],
                )
              }
            >
              Am verificat orderul
            </button>
            <button
              onClick={() => {
                const i = orders
                  .map((_, i) => (i + index + 1) % orders.length)
                  .find(needs);
                if (i !== undefined) {
                  filterBy("all");
                  choose(i);
                  show("Date");
                }
              }}
            >
              Următoarea problemă
            </button>
            <button
              disabled={busy || !!conflict}
              onClick={() => {
                window.scrollTo(0, 0);
                toggle(true);
              }}
            >
              Rezumat
            </button>
            <span role="status">
              {message ||
                (dirty
                  ? "Modificări nesalvate · interpretarea se actualizează la salvare"
                  : "Revizia " + job.revision)}
            </span>
          </div>
        </div>
      )}
    </main>
  );
}
