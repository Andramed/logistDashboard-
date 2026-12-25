import type { Operation, Order, OrderDraft } from "./api/contract";
import { tasks, when } from "./reviewModel";
import "./dispatch.css";

type Props = {
  order: OrderDraft;
  operation: Operation;
  edited?: boolean;
  original?: Order;
  showPage?: (page: number) => void;
};

export function Dispatch({
  order,
  operation,
  edited,
  original,
  showPage,
}: Props) {
  if (edited)
    return (
      <p className="pendingPages">
        Salvează ciorna pentru a recalcula sarcina și ora.
      </p>
    );
  return (
    <div className="dispatch" role="group" aria-label="Sarcina DKV">
      {operation.stages.map((stage) => {
        const note = order.actions[stage.action_index];
        const loading = stage.task === "zagruzka";
        const delivery = stage.task === "dostavka";
        const missing = !stage.time || !stage.destination;
        const stop =
          stage.source_stop_index != null
            ? original?.stops[stage.source_stop_index]
            : undefined;
        const action = original?.actions[stage.action_index];
        const page = loading
          ? (stop?.time_from.page ?? stop?.site.page ?? action?.note.page)
          : (action?.time.page ?? action?.note.page);
        return (
          <div className="dispatchStage" key={stage.action_index}>
            <div className="dispatchHead">
              <strong>{operation.line_number}</strong>
              <b>{tasks[stage.task]}</b>
              <span>
                {stage.load_state === "empty"
                  ? "Gol"
                  : stage.load_state === "loaded"
                    ? "Încărcat"
                    : "De verificat"}
              </span>
            </div>
            <div className="dispatchBody">
              {(loading || delivery) && (
                <div>
                  <small>{loading ? "Prima încărcare" : "Livrare"}</small>
                  <strong>{stage.destination || "Loc de verificat"}</strong>
                </div>
              )}
              <div>
                <small>
                  {loading
                    ? "Ora de la prima încărcare"
                    : delivery
                      ? "Sosire la TMMF"
                      : "Ora din antet"}
                </small>
                <strong className={stage.time ? "knownTime" : "checkTime"}>
                  {when({ ...stage, date: null })}
                </strong>
                {stage.date && (
                  <small className="dispatchDate">
                    {stage.date.replace(
                      /^(\d{4})-(\d{2})-(\d{2})$/,
                      "$3.$2.$1",
                    )}
                  </small>
                )}
              </div>
            </div>
            {missing && (loading || delivery) && (
              <small className="checkTime">
                {loading
                  ? "Verifică prima încărcare și ora scrisă cu pixul în programul de jos."
                  : "Verifică ora scrisă cu pixul sus în stânga. Orele de jos rămân inactive."}
              </small>
            )}
            <div className="dispatchSource">
              {note?.note && (
                <small className="dispatchNote">
                  {note.origin === "upper_left" ? "Sus în stânga" : "În colț"} ·{" "}
                  {note.note}
                </small>
              )}
              {showPage && page && order.pages.includes(page) && (
                <button onClick={() => showPage(page)}>
                  Vezi originalul · pag. {page}
                </button>
              )}
            </div>
          </div>
        );
      })}
      {order.notes.some(Boolean) && (
        <details className="dispatchRemarks">
          <summary>Remarci · {order.notes.filter(Boolean).length}</summary>
          {order.notes.map((text, i) => text && <div key={i}>{text}</div>)}
        </details>
      )}
    </div>
  );
}
