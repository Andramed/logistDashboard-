import type {
  Job,
  Issue,
  Order,
  OrderDraft,
  Operation,
  ActionDraft,
  StopDraft,
  Stage,
  Reading,
} from "./api/contract";

/** La o sosire DKV editată explicit, nu preluăm un interval tipărit inactiv. */
export function arrivalForEdit(stop: StopDraft) {
  if (!stop.arrival_role) {
    stop.time_from = stop.time_to = null;
    stop.arrival_role = "arrival";
  }
  return stop;
}

export function setActionMoment(
  action: ActionDraft,
  key: "date" | "time" | "time_to",
  value: string | null,
  delivery: boolean,
) {
  action[key] = value;
  if (delivery && key === "time" && value && action.time_role === "unknown")
    action.time_role = "arrival";
}

export function reviewStatus(
  decision: OrderDraft["decision"],
  verified: boolean,
) {
  if (!verified || decision === "pending") return "De verificat";
  return decision === "include" ? "Acceptat" : "Ignorat";
}

export function blocksOrder(issues: Issue[], index: number) {
  const path = "/orders/" + index;
  return issues.some(
    (x) =>
      x.level === "block" && (x.path === path || x.path.startsWith(path + "/")),
  );
}

// Adăugarea de pagini are două revizii (pornire și rezultat). Refolosim
// numai decizii pe care dispecerul le-a verificat în această sesiune.
export function continuedChecks(
  previous: Job,
  updated: Job,
  checked: number[],
) {
  if (
    !previous.draft ||
    !updated.draft ||
    previous.id !== updated.id ||
    previous.mode !== "private" ||
    updated.mode !== "private" ||
    updated.revision !== previous.revision + 2 ||
    updated.openai_batches?.length !==
      (previous.openai_batches?.length ?? 0) + 1 ||
    updated.draft.orders.length < previous.draft.orders.length
  )
    return [];
  const operation = (job: Job, i: number) =>
    job.operations.find((op) => op.order_index === i);
  return checked.filter((i) => {
    const prev = previous.draft!.orders[i],
      next = updated.draft!.orders[i];
    return (
      prev &&
      next &&
      next.decision !== "pending" &&
      JSON.stringify(prev) === JSON.stringify(next) &&
      JSON.stringify(operation(previous, i)) ===
        JSON.stringify(operation(updated, i)) &&
      JSON.stringify(previous.draft!.source_orders?.[i]) ===
        JSON.stringify(updated.draft!.source_orders?.[i]) &&
      !blocksOrder(updated.issues, i)
    );
  });
}

export const decisions = {
  pending: "Lasă de decis",
  include: "Include",
  exclude: "Exclude",
};
export const tasks = {
  parking: "Parcare",
  dostavka: "Dostavka",
  zagruzka: "Zagruzka",
  check: "Check",
  loading: "Încărcare",
  delivery: "Livrare",
  start: "Start",
  trailer_swap: "Schimb remorcă",
  unload_reload: "Descărcare / reîncărcare",
  other: "Alta",
  unknown: "Necunoscut",
};
export const roles = {
  appointment: "Programare",
  arrival: "Sosire",
  eta: "ETA",
  actual: "Ora efectivă",
  check: "Verificare",
  start: "Start",
  deadline: "Până la",
  unknown: "Oră fără tip",
};
export function isCorner(a: Pick<ActionDraft, "origin">) {
  return a.origin === "corner" || a.origin === "upper_left";
}
export function when(a: ActionDraft | Stage) {
  return [
    a.date,
    a.time
      ? (a.time_to ? "Interval" : roles[a.time_role]) +
        " " +
        a.time +
        (a.time_to ? " – " + a.time_to : "")
      : "Fără oră",
  ]
    .filter(Boolean)
    .join(" · ");
}
export function trailer(o: OrderDraft, op?: Operation) {
  if (op?.trailers.some((t) => t.role !== "tour"))
    return (
      (op.current_trailer || "Nespecificată") +
      " → " +
      (op.next_trailer || "Nespecificată")
    );
  return op?.tour_trailer || o.trailer || "Nespecificată";
}
export function truck(code: string | null) {
  if (code?.startsWith(" ")) return ["", " ", code.slice(1)];
  const match = code?.match(/^([a-z]+)([ -]*)(.*)$/i);
  return match && (match[2] || match[3])
    ? [match[1], match[2], match[3]]
    : ["", " ", code ?? ""];
}
export function uncertain(obj: unknown): boolean {
  if (!obj || typeof obj !== "object") return false;
  if ("quality" in obj)
    return ["uncertain", "illegible"].includes((obj as Reading).quality);
  return Object.values(obj).some(uncertain);
}
export function differences(
  local: unknown,
  remote: unknown,
  path = "",
): string[] {
  if (local === remote) return [];
  if (
    local &&
    remote &&
    typeof local === "object" &&
    typeof remote === "object"
  ) {
    return [
      ...new Set([...Object.keys(local), ...Object.keys(remote)]),
    ].flatMap((k) =>
      differences(
        Reflect.get(local, k),
        Reflect.get(remote, k),
        path + "/" + k,
      ),
    );
  }
  return [
    path +
      " · local " +
      (JSON.stringify(local) ?? "—") +
      " · server " +
      (JSON.stringify(remote) ?? "—"),
  ];
}
export function merge(a: OrderDraft, b: OrderDraft): OrderDraft {
  const conflicts = (["truck", "route", "order_ref", "trailer"] as const)
    .filter((k) => a[k] && b[k] && a[k] !== b[k])
    .map((k) => "De verificat · " + k + " · " + b[k]);
  return {
    ...a,
    decision: "pending",
    truck: a.truck || b.truck,
    route: a.route || b.route,
    order_ref: a.order_ref || b.order_ref,
    trailer: a.trailer || b.trailer,
    pages: [...new Set([...a.pages, ...b.pages])].sort((x, y) => x - y),
    header_codes: [...a.header_codes, ...b.header_codes],
    actions: [
      ...a.actions,
      ...b.actions.map((t) => ({
        ...t,
        stop_index:
          t.stop_index === null ? null : t.stop_index + a.stops.length,
      })),
    ],
    stops: [...a.stops, ...b.stops],
    references: [...a.references, ...b.references],
    notes: [...a.notes, ...b.notes, ...conflicts],
  };
}

// Keep the original reading arrays aligned with the concatenated draft.
export function evidence(source: Order[], ids: number[]): Order | undefined {
  const originals = ids.map((i) => source[i]).filter(Boolean);
  if (!originals.length) return;
  return {
    ...originals[0],
    actions: originals.flatMap((o) => o.actions),
    stops: originals.flatMap((o) => o.stops),
    notes: originals.flatMap((o) => o.notes),
    references: originals.flatMap((o) => o.references),
    header_codes: originals.flatMap((o) => o.header_codes),
  };
}
