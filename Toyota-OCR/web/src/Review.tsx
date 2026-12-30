import { count, Summary } from "./Summary";
import { useEffect, useRef, useState } from "react";
import { OrderOverview, ReviewActions } from "./QuickReview";
import { CompactReview } from "./CompactReview";
import { Catalog } from "./VehicleCatalog";
import { DkvPanel, isDkvLine, reviewIssues, useDkvPoints } from "./DkvPoints";
import {
  ArrowLeft,
  Save,
  Check,
  PencilLine,
  Files,
  ClipboardList,
  ListChecks,
} from "lucide-react";
import type { Job, OrderDraft, ReviewedOrder } from "./api/contract";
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
  blocksOrder,
  reviewStatus,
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
import "./quickReview.css";

const filters = {
  all: "Toate",
  pending: "De decis",
  include: "Incluse",
  exclude: "Excluse",
  issues: "De verificat",
  check: "Etapă de verificat",
};
const quickFilters = {
  all: "Toate",
  issues: "De verificat",
  include: "Acceptate",
  exclude: "Ignorate",
  check: "Sarcină Check",
};
const warning = "Ai modificări nesalvate. Renunți la ele?";
export default function Review({
  job,
  saved,
  back,
  initialChecks = [],
  firstNewOrder,
}: {
  job: Job;
  saved: (j: Job) => void;
  initialChecks?: number[];
  firstNewOrder?: number;
  back: (verified: number[], more?: boolean) => void;
}) {
  const [draft, setDraft] = useState(job.draft!);
  const quick = job.mode === "private";
  const [compact, setCompact] = useState(quick && draft.orders.length > 1);
  const [returnToList, setReturnToList] = useState(false);
  const [selected, select] = useState<ReviewedOrder[]>([]);
  const [summary, toggle] = useState(false);
  const dkv = useDkvPoints(job, !compact || summary);
  const startAt = Math.max(
    0,
    firstNewOrder ??
      job.draft!.orders.findIndex((_, i) => !initialChecks.includes(i)),
  );
  const [index, pick] = useState(startAt),
    [page, go] = useState(job.draft!.orders[startAt]?.pages[0] || 1);
  const [lastDecision, setLastDecision] = useState<number>();
  const saving = useRef(false);
  const formRef = useRef<HTMLElement>(null);
  const editorRef = useRef<HTMLDetailsElement>(null);
  const [filter, filterBy] = useState("all"),
    [tab, show] = useState("Date");
  const [checked, verify] = useState<number[]>(initialChecks);
  const [conflict, compare] = useState<Job>();
  useEffect(() => {
    if (conflict)
      document
        .getElementById("review-notices")
        ?.scrollIntoView({ block: "center" });
  }, [conflict]);
  const [busy, lock] = useState(false),
    [message, notify] = useState("");
  const [editing, editReading] = useState<string>();
  const locked = busy || !!editing;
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
  const currentIssues = reviewIssues(job, dkv.data?.items);
  const issues = (i: number) =>
    structure
      ? []
      : currentIssues.filter(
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
    (filter === orders[i].decision && (!quick || checked.includes(i))) ||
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
    if (dirty || editing) window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty, editing]);
  function selectOrder(i: number) {
    if (!orders[i]) return;
    formRef.current?.scrollTo(0, 0);
    if (quick) {
      show("Date");
      if (editorRef.current) editorRef.current.open = false;
      requestAnimationFrame(() =>
        formRef.current
          ?.querySelector<HTMLElement>("h2")
          ?.focus({ preventScroll: true }),
      );
    }
    pick(i);
    go(orders[i].pages[0] || 1);
    last.current = null;
    toggle(false);
  }
  function choose(i: number) {
    if (saving.current || editing) return;
    notify("");
    setLastDecision(undefined);
    selectOrder(i);
  }
  function change(edit: (d: OrderDraft) => void) {
    setLastDecision(undefined);
    const copy = structuredClone(draft);
    edit(copy.orders[index]);
    setDraft(copy);
    select((list) => list.filter((v) => v.order_index !== index));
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
    setLastDecision(undefined);
    const items = structuredClone(orders);
    items[index].pages = o.pages.includes(page)
      ? o.pages.filter((p) => p !== page)
      : [...o.pages, page].sort((a, b) => a - b);
    setDraft(withPages(items));
    select((list) => list.filter((v) => v.order_index !== index));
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
    setLastDecision(undefined);
    link(ids);
    remap(true);
    select([]);
    verify([]);
    filterBy("all");
    pick(target);
    go(items[target].pages[0]);
    notify("");
  }
  function nextOrder(verified: number[]) {
    return orders
      .map((_, i) => (i + index + 1) % orders.length)
      .find((i) => i !== index && !verified.includes(i));
  }
  function finishDecision(
    decision: OrderDraft["decision"],
    verified: number[],
  ) {
    const next = nextOrder(verified);
    const status = {
      include: "acceptat",
      exclude: "ignorat",
      pending: "lăsat pentru verificare",
    }[decision];
    verify(verified);
    notify("Orderul " + (index + 1) + " " + status + ".");
    filterBy("all");
    if (returnToList) {
      setReturnToList(false);
      setCompact(true);
      setLastDecision(undefined);
      if (next !== undefined) pick(next);
      return;
    }
    if (next !== undefined) {
      setLastDecision(index);
      selectOrder(next);
    } else {
      show("Date");
      formRef.current?.scrollTo(0, 0);
      if (editorRef.current) editorRef.current.open = false;
    }
  }
  async function save(
    decision?: OrderDraft["decision"],
    correction?: (o: OrderDraft) => void,
  ) {
    if (
      saving.current ||
      conflict ||
      !!editing !== !!correction ||
      (correction && dirty)
    )
      return;
    setLastDecision(undefined);
    if (decision === "pending" && o.decision === "pending" && !dirty) {
      select((list) => list.filter((v) => v.order_index !== index));
      finishDecision(
        decision,
        checked.filter((i) => i !== index),
      );
      return;
    }
    saving.current = true;
    lock(true);
    notify("");
    const s = signal.current.signal;
    try {
      const config = await api.settings(s);
      if (!modeAllowed(config, job.mode))
        throw Error("Verifică disponibilitatea modului local.");
      const payload = structuredClone(draft);
      payload.source_orders = origins;
      if (correction) {
        correction(payload.orders[index]);
      } else {
        if (decision) payload.orders[index].decision = decision;
        for (const item of payload.orders)
          item.truck = item.truck?.trim() || null;
      }
      const result = await api.save(job.id, job.revision, payload, s);
      if (
        result.id !== job.id ||
        result.mode !== job.mode ||
        result.status !== "review" ||
        result.revision <= job.revision ||
        !result.draft ||
        result.draft.orders.length !== orders.length ||
        (decision && result.draft.orders[index]?.decision !== decision)
      ) {
        throw Error("Răspuns neașteptat la salvare. Verifică importul.");
      }
      saved(result);
      setDraft(result.draft);
      remap(false);
      if (!result.draft.source_orders)
        sessionStorage.setItem(
          mapKey + result.revision,
          JSON.stringify(origins),
        );
      if (quick) {
        if (decision || correction)
          select((list) => list.filter((v) => v.order_index !== index));
        const blocked = (i: number) => blocksOrder(result.issues, i);
        const valid = checked.filter(
          (i) => ((!decision && !correction) || i !== index) && !blocked(i),
        );
        if (correction) {
          verify(valid);
          editReading(undefined);
          last.current = null;
          if (filter === "include" || filter === "exclude") filterBy("all");
          notify(
            blocked(index) && result.draft.orders[index].decision !== "pending"
              ? "Corectură salvată. Verifică erorile din order."
              : "Corectură salvată în ciornă. Verifică orderul.",
          );
          return;
        }
        if (decision && (decision === "pending" || !blocked(index))) {
          const verified = decision === "pending" ? valid : [...valid, index];
          finishDecision(decision, verified);
          if (
            verified.length === orders.length &&
            result.draft.orders.some((d) => d.decision === "include") &&
            !result.draft.unassigned_pages.length &&
            analyzedPages(result).size === result.page_count &&
            !result.issues.some((x) => x.level === "block")
          )
            openSummary();
          return;
        }
        verify(valid);
        if (editorRef.current) editorRef.current.open = false;
        formRef.current?.scrollTo(0, 0);
        last.current = null;
        show("Date");
        if (
          blocked(index) &&
          result.draft.orders[index].decision !== "pending"
        ) {
          notify("Ciornă salvată. Corectează erorile din acest order.");
          return;
        }
      }
      notify("Ciornă salvată · revizia " + result.revision);
    } catch (e) {
      if (e instanceof ToyotaError && e.status === 409) {
        try {
          compare(await api.job(job.id, s));
        } catch {
          notify("Conflict. Reîncearcă pentru a citi versiunea serverului.");
        }
      } else
        notify(
          e instanceof TypeError
            ? "Conexiune întreruptă. Verifică serverul și încearcă din nou."
            : e instanceof Error
              ? e.message
              : "Salvarea a eșuat.",
        );
    } finally {
      saving.current = false;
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
    editReading(undefined);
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
    select([]);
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
    const problems = issues(i).filter(
      (x) => !quick || (x.code !== "CHECK_SOURCE" && x.code !== "PENDING"),
    );
    const unclear = origins[i].some((k) => uncertain(source[k]));
    return (
      <button
        key={i}
        className="sheet"
        disabled={locked}
        aria-pressed={i === index}
        onClick={() => choose(i)}
      >
        <b>
          {i + 1} · {d.truck || "Nespecificat"}{" "}
          {checked.includes(i) && <Check />}
        </b>
        <span>
          {(quick && op?.line_number) || d.route || "—"} · {trailer(d, op)}
        </span>
        {(d.decision === "include" ||
          (job.mode !== "demo" && d.decision === "pending")) &&
          op?.stages.map((s) => (
            <small key={s.action_index}>
              {!quick && d.decision === "pending" && "Propunere · "}
              {tasks[s.task]} · {when(quick ? { ...s, date: null } : s)}{" "}
              {s.destination} {s.needs_stage_check && "· Etapă de verificat"}
            </small>
          ))}
        <small>
          Pag. {d.pages.join(", ")} ·{" "}
          {quick
            ? reviewStatus(d.decision, checked.includes(i))
            : filters[d.decision]}{" "}
          {problems.length > 0 && "· ⚠ " + problems.length}{" "}
          {unclear && (quick ? " · Citiri neclare" : " · OCR incert")}
        </small>
      </button>
    );
  }
  function edit(i = index, path = "decision") {
    if (editing) return;
    setReturnToList(compact);
    setCompact(false);
    choose(i);
    show("Date");
    filterBy("all");
    requestAnimationFrame(() => {
      if (quick && (path === "readings" || path === "pages")) {
        const details = formRef.current?.querySelector<HTMLDetailsElement>(
          path === "readings" ? ".initialReadings" : ".pageTools",
        );
        if (details) {
          details.open = true;
          details.querySelector("summary")?.focus({ preventScroll: true });
          details.scrollIntoView({ block: "start" });
        }
        return;
      }
      if (quick && path === "decision") {
        document
          .querySelector<HTMLElement>(
            ".decisionBar .orderChoices button.primary",
          )
          ?.focus({ preventScroll: true });
        return;
      }
      const controls = document.querySelectorAll<HTMLElement>(
        ".review .form [data-field]",
      );
      const target =
        Array.from(controls).find((el) => el.dataset.field === path) ??
        Array.from(controls).find((el) =>
          el.dataset.field?.startsWith(path + "/"),
        ) ??
        controls[0];
      for (
        let details = target?.closest("details");
        details;
        details = details.parentElement?.closest("details") ?? null
      ) {
        details.open = true;
      }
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
        dkv={dkv}
        draft={draft}
        origins={origins}
        checked={checked}
        dirty={dirty}
        saved={saved}
        edit={edit}
        backToList={compact ? () => toggle(false) : undefined}
        morePages={quick ? () => back(checked, true) : undefined}
        conflict={(remote) => {
          toggle(false);
          setCompact(false);
          select([]);
          compare(remote);
        }}
      />
    );
  const analyzed = analyzedPages(job);
  const remaining = draft.unassigned_pages.filter(
    (p) => !analyzed.has(p),
  ).length;
  const next = nextOrder(checked);
  const finished =
    !!o && checked.includes(index) && next === undefined && !dirty;
  const openSummary = () => {
    window.scrollTo(0, 0);
    toggle(true);
  };
  if (compact && quick && orders.length) {
    return (
      <CompactReview
        key={job.id + ":" + job.revision}
        job={job}
        checked={checked}
        selected={selected}
        select={select}
        message={message}
        back={(more) => back(checked, more)}
        summary={openSummary}
        details={(i) => {
          setReturnToList(i !== undefined);
          setCompact(false);
          filterBy("all");
          choose(i ?? index);
        }}
        accepted={(result, ids) => {
          saved(result);
          setDraft(result.draft!);
          select([]);
          const valid = [...new Set([...checked, ...ids])].filter(
            (i) => !blocksOrder(result.issues, i),
          );
          verify(valid);
          notify(
            count(ids.length) +
              (ids.length === 1 ? " acceptat" : " acceptate") +
              " în ciornă.",
          );
          const pending = orders.findIndex((_, i) => !valid.includes(i));
          if (pending !== -1) {
            pick(pending);
            go(orders[pending].pages[0] || 1);
          } else if (
            analyzed.size === result.page_count &&
            !result.draft!.unassigned_pages.length &&
            !result.issues.some((issue) => issue.level === "block")
          ) {
            openSummary();
          }
        }}
        reload={(remote) => {
          saved(remote);
          setDraft(remote.draft!);
          link(
            remote.draft!.source_orders ??
              remote.draft!.orders.map((_, i) => [i]),
          );
          verify([]);
          pick(0);
          go(remote.draft!.orders[0]?.pages[0] || 1);
          if (!remote.draft!.orders.length) setCompact(false);
          notify("Versiune reîncărcată. Verifică din nou orderele.");
        }}
      />
    );
  }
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
  const activeIssues = o ? issues(index) : [];
  const previous = job.draft!.orders[index];
  const comparison = dkv.data?.items.find((item) => item.order_index === index);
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
      disabled={locked}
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
  const editor = o && (
    <Editor
      key={index + "-" + origins[index].join("-") + "-" + job.revision}
      quick={quick}
      order={o}
      deliveryOnly={comparison?.task === "dostavka"}
      op={current}
      original={original}
      change={change}
      go={go}
    />
  );
  if (!o && !pages?.length)
    return (
      <main>
        <p>Nu există ordere de verificat.</p>
        <button onClick={() => back(checked)}>Înapoi la import</button>
      </main>
    );
  return (
    <main
      className={quick ? "review quick" : "review"}
      data-tab={tab}
      data-single={orders.length <= 1}
    >
      <div className="tools top">
        <button
          disabled={locked}
          onClick={() => {
            if (!dirty || confirm(warning)) back(checked);
          }}
        >
          <ArrowLeft /> Import
        </button>
        <h1>Verificare ordere</h1>
        <label title={quick ? "Vezi modelul și consumul în Import" : undefined}>
          {modeName(job.mode)}
        </label>
        {quick ? (
          <>
            <div className="reviewProgress">
              <span>
                Verificate · {checked.length} din {orders.length}
              </span>
              <progress
                aria-label="Ordere verificate"
                max={Math.max(1, orders.length)}
                value={checked.length}
              />
            </div>
            {orders.length > 0 && (
              <button
                type="button"
                disabled={locked || dirty || !!conflict}
                onClick={() => {
                  notify("");
                  setLastDecision(undefined);
                  setCompact(true);
                }}
              >
                <ListChecks /> Listă compactă
              </button>
            )}
            {o && (!finished || remaining > 0) && (
              <button
                className="summaryLink"
                disabled={locked || !!conflict}
                onClick={openSummary}
              >
                <ClipboardList /> Rezumat
              </button>
            )}
          </>
        ) : (
          <span>
            {count(orders.length)} · {job.page_count}{" "}
            {job.page_count === 1 ? "pagină" : "pagini"} · {checked.length}{" "}
            {checked.length === 1 ? "verificat" : "verificate"}
          </span>
        )}
      </div>
      <div className="workspace">
        <section className="rail" aria-label="Ordere">
          {orders.length ? (
            <>
              <select
                aria-label="Filtrează orderele"
                value={filter}
                disabled={locked}
                onChange={(e) => filterBy(e.target.value)}
              >
                {Object.entries(quick ? quickFilters : filters).map(
                  ([v, t]) => (
                    <option key={v} value={v}>
                      {t}
                    </option>
                  ),
                )}
              </select>
              <div className="cards">{visible.map(card)}</div>
              {!visible.length && <p>Niciun order în filtru.</p>}
              <select
                className="mobile"
                aria-label="Alege orderul"
                disabled={locked}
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
                    {quick &&
                      i !== index &&
                      " · " +
                        reviewStatus(orders[i].decision, checked.includes(i))}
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
          ref={formRef}
          onFocus={(e) => {
            if (
              e.target instanceof HTMLInputElement ||
              e.target instanceof HTMLSelectElement
            )
              last.current = e.target;
          }}
        >
          {quick && o && (
            <OrderOverview
              key={index}
              order={o}
              original={original}
              operation={current}
              index={index}
              checked={checked.includes(index)}
              changed={
                changedTask ||
                !!(
                  dirty &&
                  previous &&
                  (o.trailer !== previous.trailer ||
                    JSON.stringify(o.header_codes) !==
                      JSON.stringify(previous.header_codes))
                )
              }
              showPage={showPage}
              issues={activeIssues}
              correct={locked ? undefined : (path) => edit(index, path)}
            />
          )}
          {quick && o && previous && !structure && !conflict && (
            <Catalog
              key={job.id + ":" + job.revision + ":" + index}
              job={job}
              index={index}
              order={o}
              disabled={locked}
              change={change}
              correct={(path) => edit(index, path)}
            />
          )}
          {quick &&
            o &&
            previous &&
            !structure &&
            !conflict &&
            (comparison ? (
              <DkvPanel
                key={job.revision + ":" + index}
                item={comparison}
                job={job}
                order={o}
                saved={previous}
                disabled={locked}
                correct={(path) => edit(index, path)}
              />
            ) : (
              isDkvLine(current?.line_number) && dkv.failure
            ))}
          {!quick && o && current?.dkv_dispatch && (
            <Dispatch
              order={o}
              operation={current}
              edited={changedTask}
              original={original}
              showPage={showPage}
            />
          )}
          {(!quick || !o) && pageIndex}
          {!o ? (
            <p>
              Nu am identificat ordere. Verifică originalul și creează manual un
              order.
            </p>
          ) : (
            <>
              {!quick && (
                <>
                  <h2>
                    Orderul {index + 1} · {o.truck || "Nespecificat"}
                  </h2>
                  <small>
                    Pag. {o.pages.join(", ")} ·{" "}
                    {checked.includes(index) ? "Verificat" : "De verificat"}
                  </small>
                </>
              )}
              <fieldset disabled={busy} key={quick ? index : "edit"}>
                {quick && (
                  <>
                    <details
                      className="corrections"
                      ref={editorRef}
                      inert={!!editing}
                    >
                      <summary>
                        <PencilLine /> Corectează datele
                      </summary>
                      {editor}
                    </details>
                    {activeIssues
                      .filter(
                        (x) =>
                          x.level === "review" &&
                          x.code !== "CHECK_SOURCE" &&
                          !(comparison && x.code === "DKV_POINTS"),
                      )
                      .map((x, i) => (
                        <p key={i} className="reviewWarning">
                          {x.message}
                        </p>
                      ))}
                  </>
                )}
                {quick && (
                  <InitialReadings
                    key={index}
                    orders={origins[index]
                      .map((k) => source[k])
                      .filter(Boolean)}
                    go={showPage}
                    draft={o}
                    operation={current}
                    selectPage={go}
                    editing={editing}
                    busy={busy}
                    dirty={dirty}
                    conflict={!!conflict}
                    setEditing={(id) => {
                      if (saving.current) return;
                      editReading(id);
                      notify("");
                      last.current = null;
                    }}
                    save={(correction) => save(undefined, correction)}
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
                {!quick && editor}
                <details
                  className={quick ? "pageTools" : undefined}
                  inert={!!editing}
                >
                  <summary>
                    {quick ? (
                      <>
                        <Files />
                        {draft.unassigned_pages.length
                          ? "Organizează paginile · " +
                            draft.unassigned_pages.length +
                            " neatribuite"
                          : "Organizează paginile și orderele"}
                      </>
                    ) : (
                      "Organizează orderele ▾"
                    )}
                  </summary>
                  {quick && (
                    <>
                      {pageIndex}
                      <h3>Organizează orderele</h3>
                    </>
                  )}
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
              {!quick &&
                issues(index).map((x, i) => <p key={i}>⚠ {x.message}</p>)}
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
                {editing ? (
                  <p>
                    Corectura nu s-a salvat. Copiază textul înainte să încarci
                    versiunea nouă.
                  </p>
                ) : newBatches ? (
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
          {quick ? (
            <ReviewActions
              busy={busy}
              disabled={!!conflict || !!editing}
              dirty={dirty}
              checked={checked.includes(index)}
              hasNext={next !== undefined}
              more={remaining}
              message={
                message ||
                (editing
                  ? "Salvează corectura sau alege „Închide” pentru a renunța."
                  : "") ||
                (!dirty &&
                !checked.includes(index) &&
                !blocksOrder(job.issues, index) &&
                o.decision !== "pending"
                  ? "Decizie salvată · " +
                    (o.decision === "include" ? "acceptat" : "ignorat") +
                    ". Verifică din nou."
                  : "")
              }
              previous={lastDecision}
              choose={(i) => {
                filterBy("all");
                choose(i);
              }}
              save={save}
              revise={() => {
                filterBy("all");
                verify(checked.filter((i) => i !== index));
                notify("Alege o nouă decizie pentru acest order.");
              }}
              next={() => {
                if (next !== undefined) {
                  filterBy("all");
                  choose(next);
                }
              }}
              morePages={() => back(checked, true)}
              summary={openSummary}
            />
          ) : (
            <div className="tools">
              <button
                className="primary"
                disabled={busy || !dirty || !!conflict}
                onClick={() => save()}
              >
                <Save />
                Salvează ciorna
              </button>
              <button
                aria-pressed={checked.includes(index)}
                disabled={locked}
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
          )}
        </div>
      )}
    </main>
  );
}
