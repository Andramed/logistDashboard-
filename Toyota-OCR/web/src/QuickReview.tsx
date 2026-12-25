import {
  ArrowRight,
  Check,
  CheckCircle2,
  Clock3,
  FilePlus2,
  PencilLine,
  Save,
  Truck,
  X,
} from "lucide-react";
import type { Operation, OrderDraft, Order, Issue } from "./api/contract";
import { Dispatch } from "./Dispatch";
import { reviewStatus, tasks, when } from "./reviewModel";
import type { MouseEvent } from "react";

type OrderProps = {
  order: OrderDraft;
  original?: Order;
  operation?: Operation;
  index: number;
  checked: boolean;
  changed: boolean;
  showPage: (page: number) => void;
  issues: Issue[];
  correct?: (path: string) => void;
};

export function OrderOverview({
  order,
  original,
  operation: op,
  index,
  checked,
  changed,
  showPage,
  issues,
  correct,
}: OrderProps) {
  const paired = op?.trailers.some((t) => t.role !== "tour");
  const blocks = issues.filter(
    (x) => x.level === "block" && x.code !== "PENDING",
  );
  return (
    <div className="orderOverview">
      <div className="orderKicker">
        <span>
          Orderul {index + 1} · pag. {order.pages.join(", ")}
        </span>
        <span
          className={"decisionTag " + (checked ? order.decision : "pending")}
        >
          {checked ? <CheckCircle2 /> : <Clock3 />}
          {reviewStatus(order.decision, checked)}
        </span>
      </div>
      <div className="orderIdentity">
        <div className="truckHeading">
          <div className="truckBadge">
            <Truck />
          </div>
          <div>
            <small>Camion</small>
            <h2 tabIndex={-1}>{order.truck || "Nespecificat"}</h2>
          </div>
        </div>
        {paired ? (
          <>
            <div>
              <small>Remorcă actuală</small>
              <strong>{op?.current_trailer || "Nespecificată"}</strong>
            </div>
            <div>
              <small>Următoarea</small>
              <strong>{op?.next_trailer || "Nespecificată"}</strong>
            </div>
          </>
        ) : (
          <div>
            <small>Remorcă tură</small>
            <strong>
              {op?.tour_trailer || order.trailer || "Nespecificată"}
            </strong>
          </div>
        )}
      </div>
      {order.order_ref && (
        <small className="orderRef">Referință · {order.order_ref}</small>
      )}
      {changed || !op ? (
        <p className="pendingPages">
          Salvează ciorna pentru a vedea sarcina actualizată.
        </p>
      ) : op.dkv_dispatch ? (
        <Dispatch
          order={order}
          operation={op}
          original={original}
          showPage={showPage}
        />
      ) : (
        <div className="dispatch" role="group" aria-label="Sarcina orderului">
          {op.stages.length ? (
            op.stages.map((stage) => (
              <div className="dispatchStage" key={stage.action_index}>
                <div className="dispatchHead">
                  <strong>{op.line_number || "Linie de verificat"}</strong>
                  <b>{tasks[stage.task]}</b>
                </div>
                <div className="dispatchBody">
                  {stage.destination && (
                    <div>
                      <small>Destinație</small>
                      <strong>{stage.destination}</strong>
                    </div>
                  )}
                  <div>
                    <small>Moment</small>
                    <strong>{when(stage)}</strong>
                  </div>
                </div>
                <small className="dispatchNote">
                  {order.actions[stage.action_index]?.note}
                </small>
                {stage.needs_stage_check && (
                  <small className="checkTime">
                    Check · Verifică separat etapa camionului.
                  </small>
                )}
              </div>
            ))
          ) : (
            <div className="dispatchStage">
              <strong>{op.line_number || "Linie de verificat"}</strong>
              <p>Verifică instrucțiunile din original.</p>
            </div>
          )}
          {order.notes.some(Boolean) && (
            <details className="dispatchRemarks">
              <summary>Remarci · {order.notes.filter(Boolean).length}</summary>
              {order.notes.map((n, i) => n && <div key={i}>{n}</div>)}
            </details>
          )}
        </div>
      )}
      {blocks.map((x, i) => (
        <button
          className="fixIssue"
          disabled={!correct}
          onClick={() => correct?.(x.path.split("/").slice(3).join("/"))}
          key={i}
        >
          <PencilLine />
          {x.message}
          <ArrowRight />
        </button>
      ))}
    </div>
  );
}

type ActionsProps = {
  busy: boolean;
  disabled: boolean;
  dirty: boolean;
  checked: boolean;
  more: number;
  hasNext: boolean;
  message: string;
  previous?: number;
  choose: (i: number) => void;
  save: (decision?: OrderDraft["decision"]) => void;
  revise: () => void;
  next: () => void;
  morePages: () => void;
  summary: () => void;
};

export function ReviewActions({
  busy,
  disabled,
  dirty,
  checked,
  more,
  hasNext,
  message,
  previous,
  choose,
  save,
  revise,
  next,
  morePages,
  summary,
}: ActionsProps) {
  const hint = busy
    ? "Se salvează…"
    : message ||
      (dirty
        ? "Ai modificări nesalvate."
        : checked
          ? "Poți schimba decizia înainte să confirmi importul."
          : hasNext
            ? "Acceptă pentru a salva și a trece la următorul order."
            : "Acceptarea salvează orderul în ciornă.");
  // Un dublu clic pe primul order nu poate decide și următorul.
  function once(action: () => void) {
    return (event: MouseEvent<HTMLButtonElement>) => {
      if (event.detail < 2) action();
    };
  }
  return (
    <div className="decisionBar">
      <div className="decisionHint">
        <span role="status">{hint}</span>
        {previous !== undefined && !busy && !dirty && (
          <button disabled={disabled} onClick={() => choose(previous)}>
            Revino
          </button>
        )}
      </div>
      <fieldset
        className="orderChoices"
        disabled={busy || disabled}
        aria-label="Decizia pentru order"
      >
        {dirty ? (
          <button className="primary" onClick={once(() => save())}>
            <Save />
            Salvează ciorna
          </button>
        ) : checked ? (
          <>
            <button className="quietAction" onClick={once(revise)}>
              Schimbă decizia
            </button>
            {hasNext ? (
              <button className="primary" onClick={once(next)}>
                Următorul order <ArrowRight />
              </button>
            ) : more ? (
              <button className="primary" onClick={once(morePages)}>
                <FilePlus2 />
                Analizează alte pagini · {more}
              </button>
            ) : (
              <button className="primary" onClick={once(summary)}>
                Rezumat <ArrowRight />
              </button>
            )}
          </>
        ) : (
          <>
            <button
              className="ignoreOrder"
              onClick={once(() => save("exclude"))}
            >
              <X />
              Ignoră orderul
            </button>
            <button className="holdOrder" onClick={once(() => save("pending"))}>
              <Clock3 />
              Necesită verificare
            </button>
            <button
              className="primary acceptOrder"
              data-field="decision"
              onClick={once(() => save("include"))}
            >
              <Check />
              Acceptă orderul
            </button>
          </>
        )}
      </fieldset>
    </div>
  );
}
