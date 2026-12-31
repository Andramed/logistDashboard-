import { useEffect, useState } from "react";
import { MapPin } from "lucide-react";
import type {
  DkvComparison,
  DkvReview,
  Issue,
  Job,
  OrderDraft,
} from "./api/contract";
import { api, ToyotaError } from "./api/toyota";
import { when } from "./reviewModel";
import { compactOrderLabel } from "./CompactFields";
import "./dkvPoints.css";

const titles = {
  match: "Traseu conform",
  unconfigured: "Fără referință",
  different: "Punct diferit",
  reversed: "Colectări inversate",
  missing: "Punct lipsă",
  extra: "Punct în plus",
  sequence: "Ordine sau tip diferit",
  uncertain: "Punct neclar",
  conflict: "Variante de verificat",
};

const deliveryTitles: Partial<Record<DkvComparison["status"], string>> = {
  match: "Locul livrării corespunde",
  missing: "Livrare lipsă",
  different: "Livrare diferită",
  unconfigured: "Livrare fără referință",
};

function title(item: DkvComparison) {
  if (!item.task) return "Statut de verificat";
  return item.task === "dostavka"
    ? (deliveryTitles[item.status] ?? "Livrare de verificat")
    : titles[item.status];
}

export function deliveryTime(job: Job, item: DkvComparison) {
  const stage = job.operations
    .find((op) => op.order_index === item.order_index)
    ?.stages.find((s) => s.task === "dostavka");
  return stage ? when({ ...stage, date: null }) : "Fără oră";
}

// Numărul liniei din operations este deja formatat de server.
export function isDkvLine(line?: string | null) {
  return /^DKV[15][0-9]{2,}$/.test(line ?? "");
}

export function hasDkvWarning(item: DkvComparison) {
  return item.status !== "match" && item.status !== "unconfigured";
}

// O referință poate fi schimbată și după ultima salvare a acestei ciorne.
export function reviewIssues(job: Job, items?: DkvComparison[]): Issue[] {
  if (!items) return job.issues;
  const issues = job.issues.filter((i) => i.code !== "DKV_POINTS");
  for (const item of items)
    if (
      job.draft?.orders[item.order_index]?.decision === "include" &&
      hasDkvWarning(item)
    )
      issues.push({
        code: "DKV_POINTS",
        level: "review",
        path: "/orders/" + item.order_index + "/dkv-points",
        message: item.family + " · " + item.message,
      });
  return issues;
}

export function useDkvPoints(job: Job, active = true) {
  const { id, revision } = job;
  const enabled =
    active &&
    job.mode === "private" &&
    job.operations.some((o) => isDkvLine(o.line_number));
  const key = id + "/" + revision;
  const [result, show] = useState<{ key: string; data?: DkvReview }>();
  const [attempt, retry] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const { signal } = controller;
    api.dkvPoints(id, signal).then(
      (data) => {
        if (!signal.aborted)
          show({ key, data: data.revision === revision ? data : undefined });
      },
      () => {
        if (!signal.aborted) show({ key });
      },
    );
    return () => controller.abort();
  }, [enabled, id, key, revision, attempt]);
  const current = enabled && result?.key === key ? result : undefined;
  return {
    data: current?.data,
    update: (data: DkvReview) => show({ key, data }),
    failure:
      current && !current.data ? (
        <div className="dkvPoints" role="alert">
          Punctele fixe nu au putut fi verificate pentru această versiune.
          <button
            type="button"
            onClick={() => {
              show(undefined);
              retry(attempt + 1);
            }}
          >
            Reîncearcă verificarea punctelor
          </button>
        </div>
      ) : null,
  };
}

type Correction = (path: string) => void;

function RouteDetails({
  item,
  job,
  correct,
}: {
  item: DkvComparison;
  job: Job;
  correct?: Correction;
}) {
  const { points, reference, family } = item;
  const delivery = item.task === "dostavka";
  const pickups = delivery ? 0 : family === "DKV1" ? 2 : 1;
  let pickup = 0;
  return (
    <>
      <p>{item.message}</p>
      <div className="dkvCompare">
        <div>
          <strong>{correct ? "În ciornă" : "În order"}</strong>
          {!points.length && (
            <p>
              {delivery
                ? "Nicio livrare identificată"
                : "Fără puncte identificate"}
            </p>
          )}
          <ol>
            {points.map((point) => {
              const role =
                point.role === "pickup"
                  ? "Colectare " + ++pickup
                  : point.role === "delivery"
                    ? "Livrare"
                    : "Tip de verificat";
              const path =
                "stops/" +
                point.stop_index +
                (point.role === "unknown" ? "/kind" : "/site");
              return (
                <li key={point.stop_index}>
                  <small>
                    {role}
                    {point.uncertain && " · neclar"}
                  </small>
                  {correct ? (
                    <button
                      type="button"
                      onClick={() => correct(path)}
                      aria-label={
                        "Verifică " +
                        role +
                        " · punctul " +
                        (point.stop_index + 1)
                      }
                    >
                      {point.site || "Nespecificat"}
                    </button>
                  ) : (
                    point.site || "Nespecificat"
                  )}
                </li>
              );
            })}
          </ol>
          {delivery && <p>Sosire din antet · {deliveryTime(job, item)}</p>}
        </div>
        {item.status !== "match" && (
          <div>
            <strong>
              {reference.length
                ? "Referință locală"
                : delivery
                  ? "Etapa așteptată"
                  : item.task
                    ? "Ordinea așteptată"
                    : "Traseul complet"}
            </strong>
            <ol>
              {Array.from({ length: pickups + 1 }, (_, i) => (
                <li key={i}>
                  <small>
                    {i === pickups ? "Livrare" : "Colectare " + (i + 1)}
                  </small>
                  {reference[i]}
                </li>
              ))}
            </ol>
          </div>
        )}
      </div>
      {item.observations > 0 && (
        <p>
          {delivery
            ? "Ordere confirmate cu această livrare"
            : "Ordere confirmate cu aceste puncte în această ordine"}{" "}
          · {item.observations}
        </p>
      )}
    </>
  );
}

export function DkvPanel({
  item,
  job,
  order,
  saved,
  correct,
  disabled,
}: {
  item: DkvComparison;
  job: Job;
  order: OrderDraft;
  saved: OrderDraft;
  correct: Correction;
  disabled: boolean;
}) {
  if (
    order.route !== saved.route ||
    JSON.stringify(order.actions) !== JSON.stringify(saved.actions) ||
    order.stops.length !== saved.stops.length ||
    order.stops.some(
      (stop, i) =>
        stop.kind !== saved.stops[i].kind || stop.site !== saved.stops[i].site,
    )
  )
    return (
      <p className="dkvPoints">
        Salvează ciorna pentru a compara din nou punctele.
      </p>
    );
  const warn = hasDkvWarning(item);
  return (
    <details
      className="dkvPoints"
      data-field="dkv-points"
      tabIndex={-1}
      data-warning={warn}
      open={warn || item.task === "dostavka"}
      inert={disabled}
    >
      <summary>
        <span>
          <MapPin aria-hidden="true" /> Puncte fixe · {item.family}
        </span>
        <b>{title(item)}</b>
      </summary>
      <RouteDetails item={item} job={job} correct={correct} />
      {warn && item.eligible && (
        <p>
          Confirmarea păstrează varianta observată. Referința se schimbă doar
          prin alegere explicită.
        </p>
      )}
      {warn && !item.eligible && item.task !== "dostavka" && (
        <p>Acest traseu nu poate deveni referință.</p>
      )}
    </details>
  );
}

export function DkvReceipt({
  job,
  dkv,
}: {
  job: Job;
  dkv: ReturnType<typeof useDkvPoints>;
}) {
  const { data, failure, update } = dkv;
  const [choice, choose] = useState<number>();
  const [saving, lock] = useState(false);
  const [message, notify] = useState("");
  async function replace(item: DkvComparison) {
    if (saving || choice !== item.order_index) return;
    lock(true);
    notify("");
    try {
      const updated = await api.setDkvReference(job.id, {
        order_index: item.order_index,
        revision: job.revision,
        reference_version: item.reference_version,
      });
      update(updated);
      notify("Referința " + item.family + " a fost salvată local.");
    } catch (error) {
      if (error instanceof ToyotaError && error.status === 409) {
        notify("Referința s-a schimbat între timp. Verifică din nou punctele.");
        const current = await api.dkvPoints(job.id).catch(() => undefined);
        if (current && current.revision === job.revision) update(current);
      } else
        notify(
          "Datele importului rămân salvate. Redeschide importul pentru a verifica referința.",
        );
    } finally {
      choose(undefined);
      lock(false);
    }
  }
  if (failure) return failure;
  if (!data?.items.length) return null;
  return (
    <section className="dkvReceipt" aria-label="Referințe DKV locale">
      <h3>Referințe DKV locale</h3>
      {message && <p role="status">{message}</p>}
      {data.items.map((item) => {
        const order = job.draft?.orders[item.order_index];
        if (order?.decision !== "include") return null;
        const line = job.operations.find(
          (op) => op.order_index === item.order_index,
        )?.line_number;
        const active = choice === item.order_index;
        return (
          <details
            key={item.order_index}
            className="dkvPoints"
            data-warning={item.status !== "match"}
            open={
              hasDkvWarning(item) || (item.eligible && item.status !== "match")
            }
          >
            <summary>
              {compactOrderLabel(order, line)}
              <b>
                {item.status === "match" && item.eligible
                  ? "Referință locală"
                  : title(item)}
              </b>
            </summary>
            <RouteDetails item={item} job={job} />
            {item.eligible &&
              item.status !== "match" &&
              (active ? (
                <div className="dkvChoice">
                  <p>
                    Folosești traseul{" "}
                    {item.points.map((point) => point.site).join(" → ")} pentru
                    toate liniile {item.family}? Orderele confirmate rămân
                    neschimbate.
                  </p>
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => choose(undefined)}
                  >
                    Renunță
                  </button>
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => void replace(item)}
                  >
                    Confirmă referința {item.family}
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => {
                    notify("");
                    choose(item.order_index);
                  }}
                >
                  {item.reference.length
                    ? "Schimbă referința "
                    : "Stabilește referința "}
                  {item.family}
                </button>
              ))}
          </details>
        );
      })}
    </section>
  );
}
