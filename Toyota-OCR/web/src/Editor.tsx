import type {
  OrderDraft,
  Order,
  Operation,
  Reading,
  ActionDraft,
} from "./api/contract";
import { roles, tasks, truck, when, decisions, trailer } from "./reviewModel";
import { useState } from "react";
type Props = {
  order: OrderDraft;
  original?: Order;
  op?: Operation;
  change: (edit: (o: OrderDraft) => void) => void;
  go: (page: number) => void;
};
const zones = { corner: "Colț", body: "Mai jos", unknown: "Necunoscut" };
const stopKinds = {
  ...tasks,
  unloading: "Descărcare",
  driver_change: "Schimb șofer",
  trailer_drop: "Predare remorcă",
  trailer_pickup: "Preluare remorcă",
};
const blankAction: ActionDraft = {
  origin: "corner",
  note: null,
  kind: "unknown",
  date: null,
  time: null,
  time_to: null,
  time_role: "unknown",
  stop_index: null,
};
export function Editor({ order: o, original: r, op, change, go }: Props) {
  const [reading, focus] = useState<Reading>();
  function field(
    title: string,
    value: string | null,
    source: Reading | undefined,
    set: (ord: OrderDraft, v: string | null) => void,
    initial = source?.value,
    path?: string,
  ) {
    const modified =
      initial !== undefined && (value || null) !== (initial || null);
    return (
      <div className="entry">
        <label>
          {title}
          {source && source.quality !== "clear" && (
            <small>
              ⚠{" "}
              {
                {
                  uncertain: "Incert",
                  illegible: "Ilizibil",
                  missing: "Lipsă",
                }[source.quality]
              }
            </small>
          )}
          <input
            data-field={path}
            aria-label={title}
            placeholder="Nespecificat"
            value={value ?? ""}
            onFocus={() => {
              focus(source);
              if (source?.page) go(source.page);
            }}
            onChange={(e) => change((d) => set(d, e.target.value || null))}
          />
        </label>
        {modified && (
          <small>
            Modificat{" "}
            <button onClick={() => change((d) => set(d, initial ?? null))}>
              Restabilește valoarea citită
            </button>
          </small>
        )}
      </div>
    );
  }
  function select<T extends string>(
    name: string,
    value: T,
    options: Record<T, string>,
    set: (d: OrderDraft, v: T) => void,
    path?: string,
  ) {
    return (
      <label>
        {name}
        <select
          data-field={path}
          aria-label={name}
          value={value}
          onChange={(e) => change((d) => set(d, e.target.value as T))}
        >
          {Object.entries<string>(options).map(([v, t]) => (
            <option key={v} value={v}>
              {t}
            </option>
          ))}
        </select>
      </label>
    );
  }
  const [company, sep, number] = truck(o.truck);
  const [oldCompany, , oldNumber] = truck(r?.truck.value ?? null);
  const suppressed = op?.suppressed_action_indices ?? [];
  function action(a: ActionDraft, i: number) {
    const src = r?.actions[i];
    return (
      <div key={i} className="group">
        <b>
          {tasks[a.kind]} · {when(a)}
        </b>
        <small>
          Original · {src?.note.raw || "—"} {src?.time.raw} {src?.time_to.raw}
        </small>
        {field(
          "Nota " + (i + 1),
          a.note,
          src?.note,
          (d, v) => (d.actions[i].note = v),
          undefined,
          "actions/" + i + "/note",
        )}
        <div className="pair">
          {select("Zonă", a.origin, zones, (d, v) => (d.actions[i].origin = v))}
          {select(
            "Acțiune",
            a.kind,
            tasks,
            (d, v) => (d.actions[i].kind = v),
            "actions/" + i + "/kind",
          )}
          {(["date", "time", "time_to"] as const).map((k, j) => (
            <div key={k} data-field={"actions/" + i + "/" + k}>
              {field(
                ["Data", "Ora", "Ora finală"][j],
                a[k],
                src?.[k],
                (d, v) => (d.actions[i][k] = v),
              )}
            </div>
          ))}
          {select(
            "Rolul orei",
            a.time_role,
            roles,
            (d, v) => (d.actions[i].time_role = v),
            "actions/" + i + "/time_role",
          )}
        </div>
        <label>
          Punct asociat
          <select
            data-field={"actions/" + i + "/stop_index"}
            value={a.stop_index ?? ""}
            onChange={(e) =>
              change(
                (d) =>
                  (d.actions[i].stop_index =
                    e.target.value === "" ? null : Number(e.target.value)),
              )
            }
          >
            <option value="">Neasociat</option>
            {o.stops.map((s, k) => (
              <option key={k} value={k}>
                {k + 1} · {s.site}
              </option>
            ))}
          </select>
        </label>
      </div>
    );
  }
  function times(i: number) {
    return (["date", "time_from", "time_to"] as const).map((k, j) => (
      <div key={k} data-field={"stops/" + i + "/" + k}>
        {field(
          ["Data opririi", "De la", "Până la"][j],
          o.stops[i][k],
          r?.stops[i]?.[k],
          (d, v) => (d.stops[i][k] = v),
        )}
      </div>
    ));
  }
  const coded = o.header_codes.some((c) => /^(GEF|CEV)/i.test(c.label));
  return (
    <>
      <div className="evidence">
        {reading
          ? "Citire inițială · " +
            (reading.raw ?? "Nespecificat") +
            " · pag. " +
            (reading.page ?? "—")
          : "Selectează un câmp pentru citirea inițială"}
      </div>
      <div className="tools">
        {(Object.keys(decisions) as (keyof typeof decisions)[]).map((k) => (
          <button
            key={k}
            data-field={k === "include" ? "decision" : undefined}
            aria-pressed={o.decision === k}
            onClick={() => change((d) => (d.decision = k))}
          >
            {decisions[k]}
          </button>
        ))}
      </div>
      <h3>01 · Instrucțiuni</h3>
      <p>
        {op?.priority_source === "corner" ? "Din colț" : "Program de verificat"}
      </p>
      {o.actions.map((a, i) => !suppressed.includes(i) && action(a, i))}
      <button onClick={() => change((d) => d.actions.push({ ...blankAction }))}>
        + Adaugă notă din colț
      </button>
      {(suppressed.length > 0 ||
        (op?.stop_times_suppressed && o.stops.length > 0)) && (
        <details className="cancelled">
          <summary>Anulate prin nota din colț ▾</summary>
          {suppressed.map((i) => o.actions[i] && action(o.actions[i], i))}
          {o.stops.map((s, i) => (
            <div key={i}>
              {s.site}
              <div className="pair">{times(i)}</div>
            </div>
          ))}
        </details>
      )}
      <h3>02 · Identificatori</h3>
      <small>Camion citit · {r?.truck.raw || "Nespecificat"}</small>
      <div className="pair">
        {field(
          "Companie",
          company,
          r?.truck,
          (d, v) =>
            (d.truck =
              v || number
                ? (v ?? "") + (v && number ? sep : " ") + number
                : null),
          oldCompany,
        )}
        {field(
          "Nr. de bord",
          number,
          r?.truck,
          (d, v) =>
            (d.truck =
              company || v
                ? company + (company && v ? sep : " ") + (v ?? "")
                : null),
          oldNumber,
          "truck",
        )}
        {field(
          "Linie",
          o.route,
          r?.route,
          (d, v) => (d.route = v),
          undefined,
          "route",
        )}
        {field(
          "Referință comandă",
          o.order_ref,
          r?.order_ref,
          (d, v) => (d.order_ref = v),
          undefined,
          "order_ref",
        )}
      </div>
      {coded ? (
        <b>
          {op?.trailers.some((c) => c.role !== "tour")
            ? "Actuală → Următoarea"
            : "Remorcă tură"}{" "}
          · {trailer(o, op)}
        </b>
      ) : (
        field(
          "Remorcă",
          o.trailer,
          r?.trailer,
          (d, v) => (d.trailer = v),
          undefined,
          "trailer",
        )
      )}
      <div className="pair">
        {o.header_codes.map((c, i) => (
          <div
            key={i}
            data-field={"header_codes/" + i + "/reading"}
            tabIndex={-1}
          >
            {field(
              c.label,
              c.reading,
              r?.header_codes[i]?.reading,
              (d, v) => (d.header_codes[i].reading = v),
            )}
          </div>
        ))}
      </div>
      {o.references.map((v, i) => (
        <div key={i}>
          {field(
            "Referință " + (i + 1),
            v,
            r?.references[i],
            (d, x) => (d.references[i] = x),
          )}
        </div>
      ))}
      <details>
        <summary>Adaugă un cod de remorcă ▾</summary>
        <div className="tools">
          {["GEF 1", "GEF 2", "GEF", "CEV"].map((label) => (
            <button
              key={label}
              onClick={() =>
                change((d) => d.header_codes.push({ label, reading: null }))
              }
            >
              {label}
            </button>
          ))}
        </div>
      </details>
      <h3>03 · Puncte și observații</h3>
      {o.stops.map((s, i) => (
        <div className="group" key={i}>
          {field(
            "Punct " + (i + 1),
            s.site,
            r?.stops[i]?.site,
            (d, v) => (d.stops[i].site = v),
            undefined,
            "stops/" + i + "/site",
          )}
          <div className="pair">
            {select(
              "Tip punct",
              s.kind,
              stopKinds,
              (d, v) => (d.stops[i].kind = v),
              "stops/" + i + "/kind",
            )}
            {!op?.stop_times_suppressed && times(i)}
          </div>
        </div>
      ))}
      <button
        onClick={() =>
          change((d) =>
            d.stops.push({
              kind: "unknown",
              site: null,
              date: null,
              time_from: null,
              time_to: null,
            }),
          )
        }
      >
        + Punct
      </button>
      {o.notes.map((v, i) => (
        <div key={i}>
          {field(
            "Observație " + (i + 1),
            v,
            r?.notes[i],
            (d, x) => (d.notes[i] = x),
          )}
        </div>
      ))}
      <button onClick={() => change((d) => d.notes.push(null))}>
        + Observație
      </button>
    </>
  );
}
