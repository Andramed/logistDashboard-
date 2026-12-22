import type { Order, Reading } from "./api/contract";

type Entry = [string, Reading];
const qualities = {
  uncertain: "Incert",
  illegible: "Ilizibil",
  clear: "Clar",
  missing: "Lipsă",
};
const sources = {
  printed: "Tipărit",
  handwritten: "Scris de mână",
  mixed: "Mixt",
  unknown: "Sursă neclară",
};

// Citirile sunt din extraction. Ordinea sau corecțiile din ciornă nu le rescriu.
function entries(order: Order): Entry[] {
  const rows: Entry[] = [
    ["Camion", order.truck],
    ["Linie", order.route],
    ["Remorcă", order.trailer],
    ["ID order", order.order_ref],
  ];
  for (const code of order.header_codes)
    rows.push(["Antet · " + code.label, code.reading]);
  for (const [i, action] of order.actions.entries()) {
    const label =
      (action.origin === "upper_left"
        ? "Sus în stânga"
        : action.origin === "corner"
          ? "Colț"
          : action.origin === "body"
            ? "Mai jos"
            : "Notă") +
      " " +
      (i + 1);
    rows.push(
      [label, action.note],
      [label + " · dată", action.date],
      [label + " · oră", action.time],
      [label + " · sfârșit", action.time_to],
    );
  }
  for (const [i, stop] of order.stops.entries()) {
    const label = "Oprire " + (i + 1);
    rows.push(
      [label, stop.site],
      [label + " · dată", stop.date],
      [label + " · de la", stop.time_from],
      [label + " · până la", stop.time_to],
    );
  }
  for (const ref of order.references) rows.push(["Referință", ref]);
  for (const note of order.notes) rows.push(["Remarcă", note]);
  return rows.filter(([, item]) => item.quality !== "missing");
}

export function InitialReadings({
  orders,
  go,
}: {
  orders: Order[];
  go: (n: number) => void;
}) {
  if (!orders.length) return null;
  return (
    <details className="initialReadings">
      <summary>Ce a citit OpenAI ▾</summary>
      <p>
        Citiri inițiale, înainte de corecturi. Selectează un câmp pentru pagina
        sursă. Orele de aici includ și programul anulat.
      </p>
      {orders.map((order, k) => (
        <div key={k}>
          {orders.length > 1 && (
            <b>
              Citirea {k + 1} · pag. {order.pages.join(", ")}
            </b>
          )}
          {entries(order).map(([name, r], i) => (
            <button
              key={i}
              className="initialReading"
              data-quality={r.quality}
              onClick={() => {
                if (r.page) go(r.page);
              }}
            >
              <span>
                {name} · pag. {r.page}
              </span>
              <strong>{r.raw || "Ilizibil"}</strong>
              <small>
                {sources[r.source]} · {qualities[r.quality]}
                {r.value &&
                  r.value !== r.raw &&
                  r.quality === "clear" &&
                  " · Interpretat " + r.value}
              </small>
            </button>
          ))}
        </div>
      ))}
    </details>
  );
}
