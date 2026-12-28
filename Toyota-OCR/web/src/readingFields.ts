import type { Operation, Order, OrderDraft, Reading } from "./api/contract";
import { arrivalForEdit, setActionMoment } from "./reviewModel";
import { guides, headerGuide, type FieldGuide } from "./fieldGuides";

type Format = "text" | "note" | "date" | "time";
type Field = {
  value: string | null;
  set: (order: OrderDraft, value: string | null) => void;
  hint?: string;
  guide?: FieldGuide;
};
export type ReadingRow = {
  id: string;
  name: string;
  original: Reading;
  format: Format;
  field?: Field;
  reason?: string;
};

const ambiguous = "Verifică asocierea în „Corectează datele”.";
const inactive = "Valoare inactivă. Corectura nu schimbă programul activ.";

// La salvare serverul recalculează trailer din antet. O remorcă simplă
// nu poate fi scrisă în locul GEF 2, nici când lipsește cea actuală.
function trailerField(draft: OrderDraft, op?: Operation): Field | undefined {
  const entries = op?.trailers ?? [];
  if (!entries.length)
    return { value: draft.trailer, set: (o, v) => (o.trailer = v) };
  const role = entries.some((t) => t.role !== "tour") ? "current" : "tour";
  const targets = entries.filter((t) => t.role === role);
  if (targets.length !== 1) return;
  const label = targets[0].label;
  const i = draft.header_codes.findIndex((c) => c.label === label);
  if (i < 0) return;
  return {
    value: draft.header_codes[i].reading,
    set: (o, v) => (o.header_codes[i].reading = v),
    hint: "Se corectează și antetul " + label + ".",
  };
}

// La reunire, colecțiile se concatenează. Pot exista și elemente adăugate
// manual, observații generate sau o notă împărțită în două sarcini.
// Nu presupunem un index când sursele nu mai corespund univoc ciornei.
export function readingGroups(
  sources: Order[],
  draft: OrderDraft,
  op?: Operation,
) {
  const shared =
    sources.length > 1 ? "Valoare comună orderului reunit." : undefined;
  const keys = [
    "header_codes",
    "actions",
    "stops",
    "references",
    "notes",
  ] as const;
  type Key = (typeof keys)[number];
  const offsets: Record<Key, number> = {
    header_codes: 0,
    actions: 0,
    stops: 0,
    references: 0,
    notes: 0,
  };
  const aligned = new Set(
    keys.filter((key) => {
      const count = sources.reduce((n, s) => n + s[key].length, 0);
      return (
        count === draft[key].length ||
        (sources.length === 1 && key !== "actions" && count < draft[key].length)
      );
    }),
  );
  const first = op?.stages.find(
    (s) => s.source_stop_index != null,
  )?.source_stop_index;
  return sources.map((order, group) => {
    const rows: ReadingRow[] = [];
    function row(
      key: string,
      name: string,
      original: Reading,
      field?: Field,
      format: Format = "text",
      reason = ambiguous,
    ) {
      if (
        original.quality === "missing" &&
        original.source !== "mixed" &&
        original.source !== "handwritten"
      )
        return;
      rows.push({
        id: group + "/" + key,
        name,
        original,
        field,
        format,
        reason: field ? undefined : reason,
      });
    }
    function simple(key: "truck" | "route" | "order_ref", name: string) {
      row(key, name, order[key], {
        value: draft[key],
        set: (o, v) => (o[key] = v),
        hint: shared,
        guide: key === "order_ref" ? undefined : guides[key],
      });
    }
    simple("truck", "Camion");
    simple("route", "Linie");
    row(
      "trailer",
      "Remorcă",
      order.trailer,
      trailerField(draft, op),
      "text",
      "Corectează fiecare remorcă în rândul GEF sau CEV din antet.",
    );
    simple("order_ref", "ID order");

    order.header_codes.forEach((code, j) => {
      const i = offsets.header_codes + j;
      const entry = draft.header_codes[i];
      row(
        "header_codes/" + j,
        "Antet · " + code.label,
        code.reading,
        aligned.has("header_codes") && entry?.label === code.label
          ? {
              value: entry.reading,
              set: (o, v) => (o.header_codes[i].reading = v),
              guide: headerGuide(entry.label),
              hint: op?.trailers.some((t) => t.label === entry.label)
                ? undefined
                : "Corectezi doar antetul. Verifică separat camionul și linia în „Corectează datele”.",
            }
          : undefined,
      );
    });
    order.actions.forEach((action, j) => {
      const i = offsets.actions + j;
      const a = draft.actions[i];
      const prefix = "actions/" + j + "/";
      const name =
        {
          upper_left: "Sus în stânga",
          corner: "Colț",
          body: "Mai jos",
          unknown: "Notă",
        }[action.origin] +
        " " +
        (j + 1);
      const stage = op?.dkv_dispatch
        ? op.stages.find((s) => s.action_index === i)
        : undefined;
      const suppressed = op?.suppressed_action_indices.includes(i);
      const mapped = aligned.has("actions") && a != null;
      row(
        prefix + "note",
        name,
        action.note,
        mapped
          ? {
              value: a.note,
              set: (o, v) => (o.actions[i].note = v),
              hint: suppressed
                ? "Notă inactivă."
                : "Modifici textul notei. Ora și tipul sarcinii se corectează separat.",
            }
          : undefined,
        "note",
      );
      for (const key of ["date", "time", "time_to"] as const) {
        const label = { date: "dată", time: "oră", time_to: "sfârșit" }[key];
        const loading = stage?.task === "zagruzka";
        row(
          prefix + key,
          name + " · " + label,
          action[key],
          mapped && !loading
            ? {
                value: a[key],
                guide: guides[key],
                set: (o, v) =>
                  setActionMoment(
                    o.actions[i],
                    key,
                    v,
                    stage?.task === "dostavka",
                  ),
                hint: suppressed ? inactive : undefined,
              }
            : undefined,
          key === "date" ? "date" : "time",
          loading
            ? "La Zagruzka corectează data sau ora la prima încărcare."
            : ambiguous,
        );
      }
    });
    order.stops.forEach((stop, j) => {
      const i = offsets.stops + j;
      const target = draft.stops[i];
      const prefix = "stops/" + j + "/";
      const name = "Oprire " + (j + 1);
      const mapped = aligned.has("stops") && target != null;
      row(
        prefix + "site",
        name,
        stop.site,
        mapped
          ? { value: target.site, set: (o, v) => (o.stops[i].site = v) }
          : undefined,
      );
      for (const key of ["date", "time_from", "time_to"] as const) {
        const label = { date: "dată", time_from: "de la", time_to: "până la" }[
          key
        ];
        const arrival = first === i && key !== "date";
        const suppressed =
          op?.stop_times_suppressed || (first != null && first !== i);
        row(
          prefix + key,
          name + " · " + label,
          stop[key],
          mapped
            ? {
                value: arrival && !target.arrival_role ? null : target[key],
                guide: guides[key],
                set: (o, v) => {
                  const item = arrival
                    ? arrivalForEdit(o.stops[i])
                    : o.stops[i];
                  item[key] = v;
                },
                hint: arrival
                  ? "Prima încărcare · introdu ora scrisă cu pixul."
                  : suppressed
                    ? inactive
                    : undefined,
              }
            : undefined,
          key === "date" ? "date" : "time",
        );
      }
    });
    for (const key of ["references", "notes"] as const) {
      order[key].forEach((r, j) => {
        const i = offsets[key] + j;
        const name =
          (key === "notes" ? "Remarcă" : "Referință") + " " + (j + 1);
        row(
          key + "/" + j,
          name,
          r,
          aligned.has(key) && i < draft[key].length
            ? {
                value: draft[key][i],
                set: (o, v) => (o[key][i] = v),
              }
            : undefined,
          key === "notes" ? "note" : "text",
        );
      });
    }
    for (const key of keys) offsets[key] += order[key].length;
    return rows;
  });
}
