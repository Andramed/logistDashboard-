import {
  Wallet,
  Layers,
  Zap,
  ArrowUpRight,
  ChevronDown,
  Clock3,
} from "lucide-react";
import type { ReactNode } from "react";
import type { Snapshot } from "./api/contract";
export const fmt = (n: number) => n.toLocaleString("ro-RO");
export function Budget({
  snapshot: s,
  privateMode,
  children,
}: {
  snapshot: Snapshot | null | undefined;
  privateMode?: boolean;
  children?: ReactNode;
}) {
  return (
    <aside>
      <h2>
        <Wallet />
        Buget zilnic
        {!privateMode && (
          <a
            href="http://127.0.0.1:8765/"
            target="_blank"
            rel="noreferrer"
            aria-label="Deschide panoul complet"
          >
            <ArrowUpRight />
          </a>
        )}
      </h2>
      <p>Estimare locală · tokeni disponibili</p>
      {privateMode && (
        <small>Plafonul aplicației nu reflectă soldul contului OpenAI.</small>
      )}
      {children}
      {s === undefined ? (
        "Se încarcă…"
      ) : !s ? (
        <p>Buget indisponibil</p>
      ) : (
        <>
          {s.pools.map((p) => (
            <details key={p.group} className={p.group}>
              <summary>
                <b>
                  {p.group === "standard" ? (
                    <>
                      <Layers />
                      Standard
                    </>
                  ) : (
                    <>
                      <Zap />
                      Avansat
                    </>
                  )}
                  <ChevronDown />
                </b>
                {p.state !== "ok" && (
                  <small>
                    {p.state === "blocked" ? "Oprit" : "Buget redus"}
                  </small>
                )}
                <div className="number">
                  {fmt(p.available)} <span>/ {fmt(p.local_cap)}</span>
                </div>
                <progress
                  aria-label={"Disponibil " + p.group}
                  value={p.available}
                  max={p.local_cap || 1}
                />
              </summary>
              {Object.entries({
                Intrare: p.input_tokens,
                Ieșire: p.output_tokens,
                Rezervări: p.reserved,
                "Consum extern": p.other_usage,
                "Rezervă de siguranță": p.daily_quota - p.local_cap,
              }).map(([k, v]) => (
                <div className="stat" key={k}>
                  {k}
                  <strong>{fmt(v)}</strong>
                </div>
              ))}
            </details>
          ))}
          <div className="reset">
            <Clock3 />
            Resetare la {s.reset_at.slice(11, 16)} UTC
          </div>
          <small>Zi bugetară · {s.day_utc}</small>
        </>
      )}
    </aside>
  );
}
