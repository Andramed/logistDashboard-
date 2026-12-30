import type {
  OrderDraft,
  Order,
  Operation,
  Reading,
  ActionDraft,
} from "./api/contract";
import {
  roles,
  tasks,
  truck,
  when,
  decisions,
  trailer,
  arrivalForEdit,
  setActionMoment,
} from "./reviewModel";
import { useId, useState, type ComponentProps } from "react";
import { guides, headerGuide, type FieldGuide } from "./fieldGuides";
type Props = {
  order: OrderDraft;
  original?: Order;
  op?: Operation;
  quick?: boolean;
  deliveryOnly?: boolean;
  change: (edit: (o: OrderDraft) => void) => void;
  go: (page: number) => void;
};
const zones = {
  upper_left: "Sus în stânga",
  corner: "Colț",
  body: "Mai jos",
  unknown: "Necunoscut",
};
const stopKinds = {
  loading: tasks.loading,
  delivery: tasks.delivery,
  start: tasks.start,
  parking: tasks.parking,
  trailer_swap: tasks.trailer_swap,
  unload_reload: tasks.unload_reload,
  other: tasks.other,
  unknown: tasks.unknown,
  unloading: "Descărcare",
  driver_change: "Schimb șofer",
  trailer_drop: "Predare remorcă",
  trailer_pickup: "Preluare remorcă",
};
// O oră tipărită sau incertă poate fi comparată cu originalul, dar nu
// trebuie oferită ca valoare de restabilit pentru sosirea DKV.
function originalInk(reading?: Reading) {
  return reading?.quality === "clear" &&
    ["handwritten", "mixed"].includes(reading.source) &&
    !reading.raw?.includes("?")
    ? reading.value
    : null;
}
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

function FieldInput({
  guide,
  source,
  quick,
  ...input
}: ComponentProps<"input"> & {
  guide?: FieldGuide;
  source?: Reading;
  quick?: boolean;
}) {
  const help = useId();
  const quality = source && source.quality !== "clear" && source.quality;
  return (
    <>
      <input
        {...input}
        placeholder={guide?.example ?? "Nespecificat"}
        aria-describedby={guide || quality ? help : undefined}
      />
      {(guide || quality) && (
        <span className="fieldHelp" id={help}>
          {guide && <small>{guide.hint}</small>}
          {quality && (
            <small data-quality={quality}>
              {
                {
                  missing: "Lipsă",
                  uncertain: "Incert",
                  illegible: "Ilizibil",
                }[quality]
              }
              {quick ? " în citirea OpenAI" : " în citirea inițială"}
            </small>
          )}
        </span>
      )}
    </>
  );
}

export function Editor({
  order: o,
  original: r,
  op,
  change,
  go,
  quick,
  deliveryOnly,
}: Props) {
  const [reading, focus] = useState<{ name: string; value: Reading }>();
  function field(
    title: string,
    value: string | null,
    source: Reading | undefined,
    set: (ord: OrderDraft, v: string | null) => void,
    {
      initial = source?.value,
      path,
      guide,
    }: {
      initial?: string | null;
      path?: string;
      guide?: FieldGuide;
    } = {},
  ) {
    const modified =
      initial !== undefined && (value || null) !== (initial || null);
    return (
      <div className="entry">
        <label>
          {title}
          <FieldInput
            guide={guide}
            source={source}
            quick={quick}
            data-field={path}
            aria-label={title}
            value={value ?? ""}
            onFocus={() => {
              focus(source && { name: title, value: source });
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
  const first = op?.stages.find(
    (stage) => stage.source_stop_index != null,
  )?.source_stop_index;
  const inactiveStop = (i: number) =>
    !!op?.stop_times_suppressed || (first != null && first !== i);
  const secondaryPoint = (i: number) =>
    (op?.dkv_dispatch && o.stops[i].kind === "driver_change") ||
    (deliveryOnly && o.stops[i].kind === "loading");

  function loadingFields(i: number | null | undefined) {
    const stop = i != null ? o.stops[i] : null;
    if (!stop || i == null)
      return (
        <p>
          Adaugă un punct de tip „Încărcare” la punctele traseului și salvează
          ciorna.
        </p>
      );
    const src = r?.stops[i];
    const role = stop.arrival_role;
    const path = "stops/" + i + "/";
    return (
      <div className="arrivalFields">
        <b>Prima încărcare · punctul {i + 1}</b>
        <small>
          Verifică ora scrisă cu pixul lângă acest punct în programul de jos.
        </small>
        {!role && stop.time_from && stop.time_from !== src?.time_from.value && (
          <small>
            Oră inactivă din ciornă · {stop.time_from}. Verifică în original
            înainte de a o introduce.
          </small>
        )}
        {field(
          "Locul primei încărcări",
          stop.site,
          src?.site,
          (d, v) => (d.stops[i].site = v),
          { path: path + "site" },
        )}
        <div className="pair">
          {field(
            "Data primei încărcări",
            stop.date,
            src?.date,
            (d, v) => (d.stops[i].date = v),
            { path: path + "date", guide: guides.date },
          )}
          {select(
            "Rolul orei",
            role ?? "arrival",
            {
              arrival: roles.arrival,
              deadline: roles.deadline,
              eta: roles.eta,
            },
            (d, v) => (arrivalForEdit(d.stops[i]).arrival_role = v),
            path + "arrival_role",
          )}
          {(["time_from", "time_to"] as const).map((k, j) => {
            const original = src?.[k];
            return (
              <div key={k}>
                {field(
                  ["Ora primei încărcări", "Sfârșit interval"][j],
                  role ? stop[k] : null,
                  original,
                  (d, v) => (arrivalForEdit(d.stops[i])[k] = v),
                  {
                    initial: originalInk(original),
                    path: path + k,
                    guide: guides[k],
                  },
                )}
              </div>
            );
          })}
        </div>
      </div>
    );
  }
  function action(a: ActionDraft, i: number) {
    const src = r?.actions[i];
    const original = src?.note.raw || "—";
    const separateTimes = [src?.time.raw, src?.time_to.raw].filter(
      (t) => t && !original.includes(t),
    );
    const invalidStop =
      a.stop_index != null &&
      (a.stop_index < 0 || a.stop_index >= o.stops.length);
    const stage =
      op?.dkv_dispatch && op.stages.find((s) => s.action_index === i);
    const loading = stage && stage.task === "zagruzka";
    const delivery = stage && stage.task === "dostavka";
    const isDelivery = (s: OrderDraft["stops"][number]) =>
      s.kind === "delivery" || s.kind === "unloading";
    const linkDelivery =
      deliveryOnly &&
      delivery &&
      (a.stop_index != null || o.stops.filter(isDelivery).length > 1);
    return (
      <div key={i} className="group">
        <b>
          {tasks[a.kind]}
          {!loading && " · " + when(a)}
        </b>
        <small>Original · {[original, ...separateTimes].join(" ")}</small>
        {field(
          "Nota " + (i + 1),
          a.note,
          src?.note,
          (d, v) => (d.actions[i].note = v),
          { path: "actions/" + i + "/note" },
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
          {!loading && (
            <>
              {(["date", "time", "time_to"] as const).map((k, j) => (
                <div key={k} data-field={"actions/" + i + "/" + k}>
                  {field(
                    [
                      "Data",
                      delivery ? "Ora de sosire la TMMF" : "Ora",
                      "Ora finală",
                    ][j],
                    a[k],
                    src?.[k],
                    (d, v) => setActionMoment(d.actions[i], k, v, !!delivery),
                    {
                      initial:
                        delivery && k !== "date"
                          ? originalInk(src?.[k])
                          : undefined,
                      guide: guides[k],
                    },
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
            </>
          )}
        </div>
        {loading ? (
          loadingFields(first)
        ) : delivery ? (
          <small>
            Livrare la TMMF · verifică ora scrisă cu pixul sus în stânga.
          </small>
        ) : null}
        {((!loading && !delivery) || invalidStop || linkDelivery) && (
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
              {invalidStop && (
                <option disabled value={a.stop_index!}>
                  Punct inexistent
                </option>
              )}
              <option value="">Neasociat</option>
              {o.stops.map((s, k) => {
                const inactive = linkDelivery && !isDelivery(s);
                if (inactive && k !== a.stop_index) return null;
                return (
                  <option key={k} value={k} disabled={inactive}>
                    {k + 1} · {s.site}
                  </option>
                );
              })}
            </select>
          </label>
        )}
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
          { guide: guides[k] },
        )}
      </div>
    ));
  }
  function point(i: number) {
    const s = o.stops[i];
    return (
      <div className="group" key={i}>
        {first === i ? (
          <b>
            Punct {i + 1} · {s.site || "Loc de verificat"}
          </b>
        ) : (
          field(
            "Punct " + (i + 1),
            s.site,
            r?.stops[i]?.site,
            (d, v) => (d.stops[i].site = v),
            { path: "stops/" + i + "/site" },
          )
        )}
        <div className="pair">
          {select(
            "Tip punct",
            s.kind,
            stopKinds,
            (d, v) => (d.stops[i].kind = v),
            "stops/" + i + "/kind",
          )}
          {first !== i && !inactiveStop(i) && times(i)}
        </div>
      </div>
    );
  }
  const coded = o.header_codes.some((c) => /^(GEF|CEV)/i.test(c.label));
  return (
    <>
      <div className="evidence">
        {reading
          ? reading.name +
            " · Citire inițială · " +
            (reading.value.raw ?? "Nespecificat") +
            " · pag. " +
            (reading.value.page ?? "—")
          : "Selectează un câmp pentru citirea inițială"}
      </div>
      {!quick && (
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
      )}
      <h3>{quick ? "Sarcina camionului" : "01 · Instrucțiuni"}</h3>
      <p>
        {op?.priority_source === "corner" ? "Din colț" : "Program de verificat"}
      </p>
      {o.actions.map((a, i) => !suppressed.includes(i) && action(a, i))}
      <button onClick={() => change((d) => d.actions.push({ ...blankAction }))}>
        + Adaugă notă din colț
      </button>
      {(suppressed.length > 0 || o.stops.some((_, i) => inactiveStop(i))) && (
        <details className="cancelled">
          <summary>
            {op?.dkv_dispatch
              ? "Alte note și ore inactive"
              : "Anulate prin nota din colț"}{" "}
            ▾
          </summary>
          {suppressed.map((i) => o.actions[i] && action(o.actions[i], i))}
          {o.stops.map(
            (s, i) =>
              inactiveStop(i) && (
                <div key={i}>
                  {secondaryPoint(i) ? point(i) : s.site}
                  <div className="pair">{times(i)}</div>
                </div>
              ),
          )}
        </details>
      )}
      <h3>{quick ? "Camion, linie și remorcă" : "02 · Identificatori"}</h3>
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
          { initial: oldCompany, guide: guides.company },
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
          { initial: oldNumber, path: "truck", guide: guides.fleet },
        )}
        {field("Linie", o.route, r?.route, (d, v) => (d.route = v), {
          path: "route",
          guide: guides.route,
        })}
        {field(
          "Referință order",
          o.order_ref,
          r?.order_ref,
          (d, v) => (d.order_ref = v),
          { path: "order_ref" },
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
        field("Remorcă", o.trailer, r?.trailer, (d, v) => (d.trailer = v), {
          path: "trailer",
        })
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
              { guide: headerGuide(c.label) },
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
      <h3>{quick ? "Puncte și observații" : "03 · Puncte și observații"}</h3>
      {o.stops.map((_, i) => !secondaryPoint(i) && point(i))}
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
      {op?.dkv_dispatch && <h3>Remarcile orderului</h3>}
      {o.notes.map((v, i) => (
        <div key={i}>
          {field(
            (op?.dkv_dispatch ? "Remarcă " : "Observație ") + (i + 1),
            v,
            r?.notes[i],
            (d, x) => (d.notes[i] = x),
          )}
        </div>
      ))}
      <button onClick={() => change((d) => d.notes.push(null))}>
        {op?.dkv_dispatch ? "+ Remarcă" : "+ Observație"}
      </button>
    </>
  );
}
