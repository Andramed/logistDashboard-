import { Check, PencilLine, ScanText, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import type { Operation, Order, OrderDraft } from "./api/contract";
import { readingGroups, type ReadingRow } from "./readingFields";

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

type Change = (o: OrderDraft) => void;
type Props = {
  orders: Order[];
  draft: OrderDraft;
  operation?: Operation;
  editing?: string;
  dirty: boolean;
  busy: boolean;
  conflict: boolean;
  setEditing: (id?: string) => void;
  save: (change: Change) => void;
  go: (n: number) => void;
  selectPage: (n: number) => void;
};

function originalText({ original: r }: ReadingRow) {
  return r.raw || (r.quality === "missing" ? "Lipsă" : "Ilizibil");
}

function invalidValue(text: string, format: ReadingRow["format"]) {
  if (!text) return;
  if (format === "time" && !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(text))
    return "Scrie ora în format HH:MM, de exemplu 04:30.";
  if (format === "date") {
    const date = new Date(text + "T00:00:00Z");
    if (
      !/^\d{4}-\d{2}-\d{2}$/.test(text) ||
      !Number.isFinite(date.getTime()) ||
      date.toISOString().slice(0, 10) !== text ||
      text.startsWith("0000")
    )
      return "Scrie o dată validă în format AAAA-LL-ZZ.";
  }
}

function InlineEditor({
  row,
  save,
  close,
  busy,
  conflict,
}: {
  row: ReadingRow;
  save: Props["save"];
  close: () => void;
  busy: boolean;
  conflict: boolean;
}) {
  const { name, original, format } = row;
  const field = row.field!;
  const form = useRef<HTMLFormElement>(null);
  const help = useId();
  // Textul tastat rămâne doar în acest rând până la o salvare explicită.
  const [text, write] = useState(
    () =>
      field.value ??
      ((format === "text" || format === "note") &&
      original.quality === "uncertain"
        ? (original.raw ?? "")
        : ""),
  );
  const [error, report] = useState<string>();
  const value = text.trim() || null;
  const changed = value !== field.value;
  useEffect(() => {
    form.current
      ?.querySelector<HTMLInputElement | HTMLTextAreaElement>("input,textarea")
      ?.focus({ preventScroll: true });
    form.current?.closest(".readingRow")?.scrollIntoView({ block: "nearest" });
  }, []);
  const attrs = {
    "aria-label": "Corectează " + name,
    "aria-invalid": !!error,
    "aria-describedby": error || field.hint ? help : undefined,
    autoComplete: "off",
    spellCheck: false,
    value: text,
    onChange: (
      e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>,
    ) => {
      write(e.currentTarget.value);
      report(undefined);
    },
  };
  return (
    <form
      className="inlineReadingEdit"
      ref={form}
      onSubmit={(e) => {
        e.preventDefault();
        if (!changed || busy || conflict) return;
        const problem = invalidValue(text.trim(), format);
        if (problem) {
          report(problem);
          return;
        }
        save((o) => field.set(o, value));
      }}
      onKeyDown={(e) => {
        if (busy || e.nativeEvent.isComposing) return;
        if (e.key === "Escape") {
          e.preventDefault();
          close();
        } else if (
          e.key === "Enter" &&
          (e.ctrlKey || e.metaKey) &&
          format === "note"
        ) {
          e.preventDefault();
          form.current?.requestSubmit();
        }
      }}
    >
      <label>
        Valoare în order
        {format === "note" ? (
          <textarea rows={3} {...attrs} />
        ) : (
          <input
            {...attrs}
            placeholder={
              format === "time"
                ? "HH:MM"
                : format === "date"
                  ? "AAAA-LL-ZZ"
                  : "Nespecificat"
            }
          />
        )}
      </label>
      {(field.hint || error) && (
        <div className="readingHelp" id={help}>
          {field.hint && <small>{field.hint}</small>}
          {error && <small role="alert">{error}</small>}
        </div>
      )}
      <div className="readingButtons">
        <button
          type="button"
          onClick={close}
          title="Închide fără salvare (Esc)"
        >
          <X /> Închide
        </button>
        <button
          className="primary"
          type="submit"
          disabled={!changed || busy || conflict}
        >
          <Check />
          {busy ? "Se salvează…" : "Salvează"}
        </button>
      </div>
    </form>
  );
}

export function InitialReadings({
  orders,
  draft,
  operation,
  editing,
  setEditing,
  dirty,
  busy,
  conflict,
  save,
  go,
  selectPage,
}: Props) {
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  const previous = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!editing && previous.current)
      buttons.current.get(previous.current)?.focus({ preventScroll: true });
    previous.current = editing;
  }, [editing]);
  if (!orders.length) return null;
  const groups = readingGroups(orders, draft, operation);
  return (
    <details
      className="initialReadings"
      onToggle={(e) => {
        if (!e.currentTarget.open && editing && !busy) setEditing();
      }}
    >
      <summary
        onClick={(e) => {
          if (busy && editing) e.preventDefault();
        }}
      >
        <ScanText /> Ce a citit OpenAI
        {groups.some((rows) =>
          rows.some(
            ({ original: r }) =>
              r.quality === "uncertain" || r.quality === "illegible",
          ),
        ) && <small className="unclearReadings">Citiri neclare</small>}
      </summary>
      <p>
        Apasă pe o citire pentru pagina originală. „Editează” schimbă doar
        ciorna orderului. Aici apar și orele inactive.
      </p>
      {dirty && (
        <p className="reviewWarning">
          Salvează mai întâi modificările din formular cu „Salvează ciorna”.
        </p>
      )}
      {groups.map((rows, k) => (
        <div
          key={k}
          role={orders.length > 1 ? "group" : undefined}
          aria-label={orders.length > 1 ? "Citirea " + (k + 1) : undefined}
        >
          {orders.length > 1 && (
            <b>
              Citirea {k + 1} · pag. {orders[k].pages.join(", ")}
            </b>
          )}
          {rows.map((row) => {
            const { id, name, original: r, field } = row;
            const active = id === editing;
            const different =
              field &&
              (field.value !== null
                ? field.value !== r.value || r.quality !== "clear"
                : r.quality === "clear" && r.value != null);
            return (
              <div
                className="readingRow"
                key={id}
                data-editing={active}
                role="group"
                aria-label={"Citire · " + name}
              >
                <button
                  type="button"
                  className="initialReading"
                  data-quality={r.quality}
                  onClick={() => {
                    if (r.page) go(r.page);
                  }}
                  disabled={!r.page}
                >
                  <span>
                    {name}
                    {r.page && " · pag. " + r.page}
                  </span>
                  {different && !active ? (
                    <>
                      <span className="currentReading">
                        <strong className="draftReading">
                          {field.value || "Necompletat"}
                        </strong>
                        <span className="readingBadge">În order</span>
                      </span>
                      <span className="rawReading">
                        OpenAI · {originalText(row)}
                      </span>
                    </>
                  ) : (
                    <strong className="rawReading">
                      {active && "OpenAI · "}
                      {originalText(row)}
                    </strong>
                  )}
                  <small>
                    {sources[r.source]} · {qualities[r.quality]}
                    {r.value &&
                      r.value !== r.raw &&
                      r.quality === "clear" &&
                      !different &&
                      " · Interpretat " + r.value}
                  </small>
                </button>
                {field ? (
                  active ? (
                    <InlineEditor
                      row={row}
                      save={save}
                      close={() => setEditing()}
                      busy={busy}
                      conflict={conflict}
                    />
                  ) : (
                    <button
                      type="button"
                      className="editReading"
                      ref={(el) => {
                        if (el) buttons.current.set(id, el);
                        else buttons.current.delete(id);
                      }}
                      aria-label={"Editează " + name}
                      disabled={dirty || !!editing || conflict}
                      onClick={() => {
                        if (r.page) selectPage(r.page);
                        setEditing(id);
                      }}
                    >
                      <PencilLine /> Editează
                    </button>
                  )
                ) : (
                  <small className="readingReason">{row.reason}</small>
                )}
              </div>
            );
          })}
        </div>
      ))}
    </details>
  );
}
