import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronRight,
  ClipboardList,
  FilePlus2,
  PanelsTopLeft,
} from "lucide-react";
import type {
  CompactOrder,
  Job,
  Operation,
  Order,
  ReviewedOrder,
} from "./api/contract";
import { analyzedPages, api, ToyotaError } from "./api/toyota";
import { blocksOrder, reviewStatus, tasks, when } from "./reviewModel";
import { count } from "./Summary";
import "./compactReview.css";

type Props = {
  job: Job;
  checked: number[];
  selected: ReviewedOrder[];
  select: (items: ReviewedOrder[]) => void;
  message: string;
  details: (index?: number) => void;
  back: (more?: boolean) => void;
  summary: () => void;
  accepted: (job: Job, ids: number[]) => void;
  reload: (job: Job) => void;
};

function ActivePoint({ op, row }: { op?: Operation; row?: CompactOrder }) {
  if (!op?.stages.length) return <span>Program de verificat</span>;
  if (op.stages.length > 1 || (row?.points && !row.points.task)) {
    return (
      <div className="compactStage">
        <strong>Etapă de verificat</strong>
        <span>{op.stages.map((stage) => tasks[stage.task]).join(" · ")}</span>
      </div>
    );
  }
  return op.stages.map((stage) => {
    const delivery =
      stage.task === "dostavka" && row?.points?.task === "dostavka";
    const places = row?.points?.points ?? [];
    // La livrare, destinația operațională nu înlocuiește un punct lipsă din ciornă.
    const site = delivery
      ? places.length === 1
        ? places[0].site || "Loc neclar"
        : places.length
          ? "Mai multe livrări"
          : "Livrare lipsă"
      : stage.destination;
    return (
      <div className="compactStage" key={stage.action_index}>
        <strong>
          {tasks[stage.task]}
          {delivery && stage.destination && " · " + stage.destination}
        </strong>
        <span>{site || "Punct de verificat"}</span>
        {stage.task === "zagruzka" && places.length > 1 && (
          <small>
            Apoi ·{" "}
            {places
              .slice(1)
              .map((p) => p.site || "Neclar")
              .join(" → ")}
          </small>
        )}
      </div>
    );
  });
}

function Checks({
  row,
  verified,
  original,
}: {
  row: CompactOrder;
  verified: boolean;
  original?: Order;
}) {
  const blocks = row.issues.some((v) => v.level === "block");
  const unclear = original
    ? [
        ...new Set(
          [
            original.route,
            original.truck,
            original.trailer,
            ...original.header_codes.map((c) => c.reading),
          ]
            .filter((r) => r.quality === "uncertain" && r.raw)
            .map((r) => r.raw),
        ),
      ]
    : [];
  const information = [
    row.new_vehicle && "Identificator nou pe linie",
    row.points?.status === "unconfigured" && "Fără referință locală",
    row.handwritten > 0 && "Manuscris sau mixt (" + row.handwritten + ")",
  ].filter(Boolean);
  return (
    <>
      {!row.eligible && (!verified || blocks) && (
        <strong className={blocks ? "compactBlock" : "compactWarning"}>
          <AlertTriangle /> {blocks ? "Blocaj" : "Verifică individual"}
        </strong>
      )}
      {row.issues.map((v, i) => (
        <small
          key={i}
          className={v.level === "block" ? "compactBlock" : "compactWarning"}
        >
          {v.message}
          {v.code === "UNCLEAR" &&
            unclear.length > 0 &&
            " " + unclear.join(" · ")}
        </small>
      ))}
      {!!information.length && <small>{information.join(" · ")}</small>}
      {row.eligible && !row.issues.length && !information.length && (
        <small>Fără avertismente</small>
      )}
    </>
  );
}

export function CompactReview({
  job,
  checked,
  selected,
  select,
  message,
  details,
  back,
  summary,
  accepted,
  reload,
}: Props) {
  const draft = job.draft!;
  const orders = draft.orders;
  const [items, setItems] = useState<CompactOrder[]>();
  const [error, report] = useState("");
  const [stale, requireReload] = useState(false);
  const [attempt, retry] = useState(0);
  const [busy, lock] = useState(false);
  const [filter, setFilter] = useState("all");
  const saving = useRef(false);
  const { id, revision } = job;
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    api.compactReview(id, signal).then(
      (data) => {
        if (signal.aborted) return;
        if (
          data.revision !== revision ||
          !Array.isArray(data.items) ||
          data.items.length !== orders.length ||
          data.items.some(
            (row, i) => row?.order_index !== i || !Array.isArray(row.issues),
          )
        ) {
          requireReload(true);
          report("Lista s-a schimbat. Reîncarcă înainte de verificare.");
          return;
        }
        setItems(data.items);
      },
      (reason) => {
        if (signal.aborted) return;
        if (reason instanceof ToyotaError && reason.status === 409) {
          requireReload(true);
          report("Starea importului s-a schimbat. Încarcă versiunea curentă.");
        } else {
          report(
            "Nu am putut verifica lista. Încearcă din nou sau verifică individual.",
          );
        }
      },
    );
    return () => controller.abort();
  }, [id, revision, orders.length, attempt]);

  const analyzed = analyzedPages(job);
  const remaining = job.page_count - analyzed.size;
  const available = draft.unassigned_pages.filter(
    (p) => !analyzed.has(p),
  ).length;
  const unassigned = draft.unassigned_pages.length - available;
  const canChoose = (i: number) =>
    !!items?.[i]?.eligible && !checked.includes(i);
  const reviewed = selected.filter(
    (v) =>
      canChoose(v.order_index) &&
      v.reference_version ===
        (items?.[v.order_index]?.points?.reference_version ?? null),
  );
  // O corectură la alt order poate face o selecție veche neeligibilă.
  // O bifă invalidată nu se reactivează dacă se schimbă din nou ciorna.
  useEffect(() => {
    if (items && reviewed.length !== selected.length) select(reviewed);
  }, [items, reviewed, selected.length, select]);
  const filtered = orders
    .map((_, i) => i)
    .filter(
      (i) =>
        filter === "all" ||
        (filter === "available" && canChoose(i)) ||
        (filter === "issues" &&
          !checked.includes(i) &&
          items &&
          !items[i].eligible) ||
        (filter === "checked" && checked.includes(i)),
    );
  const disabled = busy || stale;
  const allChecked = checked.length === orders.length;
  async function refresh() {
    if (saving.current) return;
    saving.current = true;
    lock(true);
    try {
      const remote = await api.job(id);
      if (
        remote.id !== id ||
        remote.mode !== job.mode ||
        !remote.draft ||
        !["review", "confirmed"].includes(remote.status)
      )
        throw Error();
      select([]);
      reload(remote);
      setItems(undefined);
      report("");
      requireReload(false);
      retry((n) => n + 1);
    } catch {
      report("Nu am putut reîncărca importul. Verifică serverul local.");
    } finally {
      saving.current = false;
      lock(false);
    }
  }
  async function accept() {
    if (!items || disabled || saving.current || !reviewed.length) return;
    saving.current = true;
    lock(true);
    report("");
    const ids = reviewed.map((v) => v.order_index);
    try {
      const result = await api.acceptGroup(id, { revision, reviewed });
      const expected = structuredClone(draft);
      for (const i of ids) expected.orders[i].decision = "include";
      if (
        result.id !== id ||
        result.mode !== job.mode ||
        result.status !== "review" ||
        result.revision !== revision + 1 ||
        JSON.stringify(result.draft) !== JSON.stringify(expected) ||
        JSON.stringify(result.extraction) !== JSON.stringify(job.extraction) ||
        JSON.stringify(result.operations) !== JSON.stringify(job.operations) ||
        ids.some((i) => blocksOrder(result.issues, i))
      )
        throw Error("Verifică rezultatul salvării.");
      accepted(result, ids);
    } catch (e) {
      select([]);
      requireReload(true);
      report(
        e instanceof ToyotaError
          ? e.message
          : "Nu am putut verifica salvarea. Reîncarcă pentru a vedea deciziile.",
      );
    } finally {
      saving.current = false;
      lock(false);
    }
  }
  return (
    <main className="review quick compact">
      <div className="tools top">
        <button type="button" disabled={busy} onClick={() => back()}>
          <ArrowLeft /> Import
        </button>
        <h1>Verificare ordere</h1>
        <div className="reviewProgress">
          <span>
            Verificate · {checked.length} din {orders.length}
          </span>
          <progress
            aria-label="Ordere verificate"
            max={orders.length}
            value={checked.length}
          />
        </div>
        <button type="button" disabled={disabled} onClick={() => details()}>
          <PanelsTopLeft /> Verificare individuală
        </button>
      </div>
      <div className="compactToolbar">
        <div>
          <h2>
            Listă compactă <span>{count(orders.length)}</span>
          </h2>
          <p>
            Bifează fiecare order verificat. Deschide detaliile pentru original
            și corecturi.
          </p>
        </div>
        <select
          aria-label="Filtrează lista"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        >
          <option value="all">Toate orderele</option>
          <option value="available">Eligibile pentru grup</option>
          <option value="issues">Necesită detalii</option>
          <option value="checked">Decizii verificate</option>
        </select>
      </div>
      {error && (
        <div className="compactAlert" role="alert">
          {error}
          {stale ? (
            <button type="button" disabled={busy} onClick={refresh}>
              Încarcă versiunea serverului
            </button>
          ) : (
            <button
              type="button"
              onClick={() => {
                report("");
                retry(attempt + 1);
              }}
            >
              Reîncearcă
            </button>
          )}
        </div>
      )}
      {(unassigned > 0 || draft.unassigned_notes.length > 0) && (
        <p className="compactWarning">
          De verificat în rezumat · Pagini analizate fără order {unassigned} ·
          Note neatribuite {draft.unassigned_notes.length}
        </p>
      )}
      {job.issues
        .filter((issue) => issue.code === "COVERAGE")
        .map((issue) => (
          <div key={issue.path} role="alert">
            Blocaj · {issue.message}
          </div>
        ))}
      <section className="compactList" aria-label="Lista orderelor">
        <div className="compactColumns compactHeaders" aria-hidden="true">
          <span>Order</span>
          <span>Linie · Camion</span>
          <span>Remorci</span>
          <span>Etapă · Punct activ</span>
          <span>Moment</span>
          <span>Verificări</span>
          <span>Decizie</span>
          <span />
        </div>
        {filtered.map((i) => {
          const order = orders[i];
          const op = job.operations.find((o) => o.order_index === i);
          const paired = op?.trailers.some((t) => t.role !== "tour");
          const row = items?.[i];
          const sources = draft.source_orders?.[i] ?? [i];
          const original =
            sources.length === 1
              ? job.extraction?.orders[sources[0]]
              : undefined;
          const verified = checked.includes(i);
          const chosen = reviewed.some((v) => v.order_index === i);
          return (
            <article
              key={i}
              className="compactColumns compactRow"
              aria-label={"Orderul " + (i + 1)}
              data-checked={verified}
              data-selected={chosen}
            >
              <div className="compactNumber">
                <strong>#{i + 1}</strong>
                <small>Pag. {order.pages.join(", ")}</small>
              </div>
              <div className="compactIdentity">
                <strong>
                  {op?.line_number || order.route || "Fără linie"}
                </strong>
                <span>{order.truck || "Fără camion"}</span>
                {order.order_ref && <small>{order.order_ref}</small>}
              </div>
              <div className="compactTrailers">
                {paired ? (
                  <>
                    <div>
                      <small>GEF 1</small> {op?.current_trailer || "—"}
                    </div>
                    <div>
                      <small>GEF 2</small> {op?.next_trailer || "—"}
                    </div>
                  </>
                ) : (
                  <div>
                    <small>
                      {op?.trailers.find((t) => t.role === "tour")?.label ||
                        "Tură"}
                    </small>{" "}
                    {op?.tour_trailer || order.trailer || "—"}
                  </div>
                )}
              </div>
              <div className="compactPoint">
                <ActivePoint op={op} row={row} />
              </div>
              <div className="compactMoment">
                {op?.stages.length
                  ? op.stages.map((stage) => (
                      <div key={stage.action_index}>
                        <strong>{when({ ...stage, date: null })}</strong>
                        {stage.date && <small>{stage.date}</small>}
                      </div>
                    ))
                  : "Fără oră"}
              </div>
              <div className="compactChecks">
                {row ? (
                  <Checks row={row} verified={verified} original={original} />
                ) : error ? (
                  "Verificare indisponibilă"
                ) : (
                  "Se verifică…"
                )}
              </div>
              <div className="compactDecision">
                {verified ? (
                  <strong>
                    <CheckCircle2 />
                    {reviewStatus(order.decision, true)}
                  </strong>
                ) : (
                  <label>
                    <input
                      type="checkbox"
                      aria-label={"Am verificat orderul " + (i + 1)}
                      disabled={disabled || !canChoose(i)}
                      checked={chosen}
                      onChange={(e) => {
                        const rest = reviewed.filter(
                          (v) => v.order_index !== i,
                        );
                        select(
                          e.target.checked
                            ? [
                                ...rest,
                                {
                                  order_index: i,
                                  reference_version:
                                    row?.points?.reference_version ?? null,
                                },
                              ]
                            : rest,
                        );
                      }}
                    />
                    {chosen
                      ? "Selectat"
                      : canChoose(i)
                        ? "Am verificat"
                        : "În așteptare"}
                  </label>
                )}
              </div>
              <button
                type="button"
                className="compactDetails"
                disabled={disabled}
                aria-label={"Detalii order " + (i + 1)}
                onClick={() => details(i)}
              >
                Detalii <ChevronRight />
              </button>
            </article>
          );
        })}
        {!filtered.length && <p>Niciun order în acest filtru.</p>}
      </section>
      <div className="compactFooter">
        <div>
          <strong className={remaining ? "compactWarning" : ""}>
            Pagini analizate · {analyzed.size} din {job.page_count}
          </strong>
          <span role="status">
            {remaining
              ? "Confirmarea așteaptă procesarea tuturor paginilor."
              : message ||
                "Acceptarea selecției salvează doar deciziile în ciornă."}
          </span>
        </div>
        {available > 0 && (
          <button
            type="button"
            disabled={disabled || !!reviewed.length}
            onClick={() => back(true)}
          >
            <FilePlus2 /> Analizează alte pagini · {available}
          </button>
        )}
        <button
          type="button"
          className={allChecked && !remaining ? "primary" : ""}
          disabled={disabled || !!reviewed.length}
          onClick={summary}
        >
          <ClipboardList /> Rezumat
        </button>
        {!allChecked && (
          <button
            type="button"
            disabled={disabled || !reviewed.length}
            className="primary"
            onClick={(e) => {
              if (e.detail < 2) void accept();
            }}
          >
            <Check />{" "}
            {busy ? "Se salvează…" : "Acceptă selecția · " + reviewed.length}
          </button>
        )}
      </div>
    </main>
  );
}
