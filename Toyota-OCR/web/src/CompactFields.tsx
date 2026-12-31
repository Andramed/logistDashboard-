import type { DkvComparison, Operation, OrderDraft } from "./api/contract";
import { tasks, when } from "./reviewModel";
import "./compactReview.css";

function ActivePoint({
  op,
  comparison,
}: {
  op?: Operation;
  comparison?: DkvComparison | null;
}) {
  if (!op?.stages.length) return <span>Program de verificat</span>;
  if (op.stages.length > 1 || (comparison && !comparison.task)) {
    return (
      <div className="compactStage">
        <strong>Etapă de verificat</strong>
        <span>{op.stages.map((stage) => tasks[stage.task]).join(" · ")}</span>
      </div>
    );
  }
  return op.stages.map((stage) => {
    const delivery =
      stage.task === "dostavka" && comparison?.task === "dostavka";
    const pendingDelivery =
      stage.task === "dostavka" && op.dkv_dispatch && !comparison;
    const places = comparison?.points ?? [];
    // La livrare, destinația operațională nu înlocuiește un punct lipsă din ciornă.
    const site = delivery
      ? places.length === 1
        ? places[0].site || "Loc neclar"
        : places.length
          ? "Mai multe livrări"
          : "Livrare lipsă"
      : pendingDelivery
        ? "Punct neverificat"
        : stage.destination;
    return (
      <div className="compactStage" key={stage.action_index}>
        <strong>
          {tasks[stage.task]}
          {(delivery || pendingDelivery) &&
            stage.destination &&
            " · " + stage.destination}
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

export function compactOrderLabel(order: OrderDraft, line?: string | null) {
  return [
    line || order.route,
    order.truck,
    order.order_ref,
    "pag. " + order.pages.join(", "),
  ]
    .filter(Boolean)
    .join(" · ");
}

export function CompactHeadings() {
  return (
    <>
      <span>Linie · Camion</span>
      <span>Remorci</span>
      <span>Etapă · Punct activ</span>
      <span>Moment</span>
    </>
  );
}

export function CompactFields({
  order,
  op,
  comparison,
  showPages,
}: {
  order: OrderDraft;
  showPages?: boolean;
  op?: Operation;
  comparison?: DkvComparison | null;
}) {
  const paired = op?.trailers.some((t) => t.role !== "tour");
  return (
    <>
      <div className="compactIdentity">
        <strong>{op?.line_number || order.route || "Fără linie"}</strong>
        <span>{order.truck || "Fără camion"}</span>
        {order.order_ref && <small>{order.order_ref}</small>}
        {showPages && !!order.pages.length && (
          <small>Pag. {order.pages.join(", ")}</small>
        )}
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
              {op?.trailers.find((t) => t.role === "tour")?.label || "Tură"}
            </small>{" "}
            {op?.tour_trailer || order.trailer || "—"}
          </div>
        )}
      </div>
      <div className="compactPoint">
        <ActivePoint op={op} comparison={comparison} />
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
    </>
  );
}
