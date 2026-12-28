import { useEffect, useState } from "react";
import { BookOpen } from "lucide-react";
import type {
  Job,
  OrderDraft,
  VehicleCatalog,
  VehicleMatch,
} from "./api/contract";
import { api } from "./api/toyota";
import "./vehicleCatalog.css";

type Props = {
  job: Job;
  index: number;
  order: OrderDraft;
  disabled: boolean;
  change: (edit: (draft: OrderDraft) => void) => void;
  correct: (path: string) => void;
};

const descriptions = {
  known: "În catalog",
  new: "Nou · se memorează la confirmarea importului",
  conflict: "Apare pe altă linie. Verifică asocierea.",
  single: "O potrivire · verifică originalul",
  ambiguous: "Mai multe potriviri · alege după original",
  unmatched: "Fără potrivire · verifică identificatorul",
  empty: "Necompletat",
};

function value(order: OrderDraft, item: VehicleMatch) {
  return item.header_index === null
    ? order[item.kind]
    : order.header_codes[item.header_index].reading;
}

export function Catalog({
  job,
  index,
  order,
  disabled,
  change,
  correct,
}: Props) {
  const [view, setView] = useState<VehicleCatalog>();
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  const saved = job.draft!.orders[index];
  const { id, revision } = job;

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    api.catalog(id, index, signal).then(
      (result) => {
        if (signal.aborted) return;
        if (result.revision === revision && result.order_index === index)
          setView(result);
        else setFailed(true);
      },
      () => {
        if (!signal.aborted) setFailed(true);
      },
    );
    return () => controller.abort();
  }, [id, index, revision, attempt]);

  if (failed)
    return (
      <div className="vehicleCatalog">
        Catalogul local nu este disponibil pentru această versiune. Poți
        verifica manual.
        <button
          type="button"
          disabled={disabled}
          onClick={() => {
            setFailed(false);
            retry(attempt + 1);
          }}
        >
          Reîncearcă
        </button>
      </div>
    );
  if (!view) return null;
  if (!view.enabled)
    return (
      <p className="vehicleCatalog">
        PDF demonstrativ · catalogul local este dezactivat.
      </p>
    );
  if (
    order.route !== saved.route ||
    order.header_codes.length !== saved.header_codes.length ||
    order.header_codes.some((c, i) => c.label !== saved.header_codes[i].label)
  )
    return (
      <p className="vehicleCatalog">
        Salvează ciorna pentru a actualiza potrivirile din catalog.
      </p>
    );
  if (!view.line)
    return (
      <div className="vehicleCatalog">
        Catalogul are nevoie de linia completă.
        <button
          type="button"
          disabled={disabled}
          onClick={() => correct("route")}
        >
          Verifică linia
        </button>
      </div>
    );

  return (
    <section className="vehicleCatalog" aria-label="Catalog local">
      <div className="catalogTitle">
        <BookOpen aria-hidden="true" /> Catalog local · {view.line}
      </div>
      {view.items.every((item) => item.status === "empty") &&
        !view.trucks.length &&
        !view.trailers.length && (
          <span>Linia nu are încă vehicule confirmate.</span>
        )}
      {view.items.map((item) => {
        const { kind, header_index: i, status, observed, candidates } = item;
        const name =
          i !== null
            ? order.header_codes[i].label
            : kind === "truck"
              ? "Camion"
              : "Remorcă";
        const path = i === null ? kind : "header_codes/" + i + "/reading";
        const choices = kind === "truck" ? view.trucks : view.trailers;
        const current = value(order, item);
        const edited = current !== value(saved, item);
        const display = edited ? current : observed;
        const manual = choices.filter((choice) => choice !== current);
        const message =
          status === "new" && order.decision === "exclude"
            ? "Order ignorat · nu se memorează"
            : descriptions[status];
        if (!edited && status === "empty" && !choices.length) return null;
        function choose(selected: string) {
          if (disabled || edited || !choices.includes(selected)) return;
          change((draft) => {
            if (i !== null) draft.header_codes[i].reading = selected;
            else draft[kind] = selected;
          });
        }
        return (
          <div
            key={path}
            role="group"
            aria-label={name + " · catalog"}
            className="catalogField"
            data-state={edited ? "edited" : status}
          >
            <span className="catalogText">
              <b>
                {name}
                {display && " · " + display}
              </b>
              <span>{edited ? "Modificat în ciornă" : message}</span>
            </span>
            {!edited &&
              candidates.map((candidate) => (
                <button
                  type="button"
                  key={candidate}
                  disabled={disabled}
                  onClick={(event) => {
                    if (event.detail < 2) choose(candidate);
                  }}
                >
                  Folosește {candidate}
                </button>
              ))}
            {!edited &&
              !candidates.length &&
              !!manual.length &&
              (status !== "known" || choices.length > 1) && (
                <select
                  aria-label={"Alege manual · " + name}
                  value=""
                  disabled={disabled}
                  onChange={(e) => choose(e.target.value)}
                >
                  <option value="" disabled>
                    Alege manual
                  </option>
                  {manual.map((choice) => (
                    <option key={choice} value={choice}>
                      {choice}
                    </option>
                  ))}
                </select>
              )}
            {(edited ||
              status === "conflict" ||
              status === "unmatched" ||
              !!candidates.length) && (
              <button
                type="button"
                className="catalogEdit"
                aria-label={"Editează " + name + " în ciornă"}
                disabled={disabled}
                onClick={() => correct(path)}
              >
                Editează
              </button>
            )}
          </div>
        );
      })}
    </section>
  );
}
