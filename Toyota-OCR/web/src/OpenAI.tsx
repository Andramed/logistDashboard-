import { useState, useEffect, useRef } from "react";
import { Sparkles, ShieldCheck, Send, X, Eye, ChartColumn } from "lucide-react";
import type { Job, Settings, Snapshot, Decision } from "./api/contract";
import { api, ToyotaError } from "./api/toyota";
import { fmt } from "./Budget";
import "./openai.css";

const errors: Record<string, string> = {
  MISSING_KEY:
    "Configurează OPENAI_API_KEY în Toyota-OCR/.env și repornește PORNESTE-OPENAI.bat.",
  OPENAI_CONNECTION:
    "Nu am putut contacta OpenAI. Verifică internetul și accesul la api.openai.com.",
  MODEL_UNAVAILABLE:
    "Nu am găsit un model compatibil în proiect. Verifică accesul la GPT-5.4 sau GPT-6.",
  INVALID_MODEL_LIST:
    "Lista de modele nu a putut fi citită. Reîncearcă verificarea.",
  SESSION_REQUIRED:
    "Redeschide aplicația folosind linkul din consola PORNESTE-OPENAI.bat.",
  OPENAI_HTTP_400:
    "OpenAI a respins cererea. Verifică formatul paginilor și încearcă o singură pagină.",
  OPENAI_HTTP_401:
    "OpenAI nu a acceptat cheia. Verifică cheia și ID-ul proiectului, apoi repornește aplicația.",
  OPENAI_HTTP_403:
    "Proiectul nu are permisiunea cerută. Verifică accesul la model și drepturile cheii.",
  OPENAI_HTTP_404:
    "Modelul nu este disponibil. Actualizează lista prin „Verifică accesul” și alege un model.",
  OPENAI_HTTP_429:
    "Limită OpenAI atinsă. Verifică soldul, limitele și consumul în contul API înainte de o nouă cerere.",
  DAILY_LIMIT:
    "Plafonul zilnic local nu permite această cerere. Poți continua cu OCR local.",
  REQUEST_LIMIT: "Cererea depășește plafonul local. Alege mai puține pagini.",
  UTC_RESET_NEAR:
    "Bugetul se reînnoiește în curând. Încearcă după ora 00:00 UTC.",
  CHECK_USAGE_BEFORE_RETRY:
    "Cererea s-a întrerupt și poate fi facturată. Verifică Usage în contul OpenAI înainte de a reîncerca.",
  USAGE_UNKNOWN:
    "Consumul nu a putut fi stabilit. Rezervarea rămâne activă. Verifică Usage în contul OpenAI.",
  LEDGER_UNAVAILABLE:
    "Registrul local al consumului nu este disponibil. Verifică bugetul înainte de a reîncerca.",
  INVALID_INPUT_COUNT:
    "Numărarea tokenilor nu a reușit. Generarea nu a pornit.",
  RENDER_FAILED:
    "Nu s-a putut pregăti imaginea paginii. Verifică PDF-ul sau alege altă pagină.",
  INVALID_SOURCE_PAGE:
    "Răspunsul indică pagini nevalide. Nu am adăugat ordere din această cerere.",
  INVALID_OUTPUT:
    "Rezultatul nu respectă structura Toyota. Nu am adăugat ordere din această cerere.",
  INCOMPLETE:
    "Răspuns incomplet. Verifică tokenii consumați și selectează mai puține pagini.",
  REFUSED: "OpenAI a refuzat recunoașterea. Verifică manual documentul.",
};
export function describeError(code: string) {
  return (
    errors[code] ??
    "OpenAI nu a putut finaliza cererea. Verifică accesul la model și consumul înainte să reîncerci."
  );
}

const modelKey = "toyota.openaiModel";
// Distinct de "" (acces valid, fără model ales) și null (sesiune nouă).
const needsCheck = "check-required";

function displayModel(id: string) {
  if (id.startsWith("gpt-5.4")) return "GPT-5.4";
  const [, version, family] = id.split("-");
  return "GPT-" + version + " " + family[0].toUpperCase() + family.slice(1);
}

export function useModel(
  settings: Settings | undefined,
  update: (s: Settings) => void,
) {
  const [choice, setChoice] = useState(() => sessionStorage.getItem(modelKey));
  const [checking, setChecking] = useState(false);
  const [message, setMessage] = useState("");
  // Reîncărcarea paginii poate aduce o listă veche dacă verificarea nu a ajuns la server.
  const models =
    choice === needsCheck
      ? []
      : (settings?.openai_models ??
        (settings?.openai_model ? [settings.openai_model] : []));
  const preferred = choice ?? settings?.openai_model ?? "";
  const model = models.includes(preferred) ? preferred : "";

  function select(name: string) {
    sessionStorage.setItem(modelKey, name);
    setChoice(name);
  }

  async function check() {
    if (checking || !settings) return;
    setChecking(true);
    setMessage("");
    try {
      const result = await api.checkOpenAI(AbortSignal.timeout(20000));
      update({ ...settings, openai_models: result.models });
      if (!result.models.includes(preferred)) select("");
    } catch (e) {
      const code =
        e instanceof ToyotaError ? e.problem.code : "OPENAI_CONNECTION";
      select(needsCheck);
      setMessage(describeError(code));
    } finally {
      setChecking(false);
    }
  }
  return { model, models, checking, message, select, check };
}

type ModelChoice = ReturnType<typeof useModel>;

export function Access({
  settings,
  choice,
  busy,
  reset,
}: {
  settings: Settings;
  choice: ModelChoice;
  busy: boolean;
  reset?: () => void;
}) {
  const { model, models, checking, message, select, check } = choice;
  if (!settings.openai_configured)
    return (
      <div className="aiInfo" role="alert">
        <b>Cheia OpenAI lipsește sau este invalidă</b>
        <p>{errors.MISSING_KEY} Păstrează cheia pe calculatorul tău.</p>
      </div>
    );
  const checked =
    !!settings.openai_models?.length && !!models.length && !checking;
  return (
    <div className="aiInfo">
      <div className="aiLine">
        <b>
          <ShieldCheck />
          {checked ? "Acces la model verificat" : "Cheie detectată local"}
        </b>
        <button
          disabled={checking || busy}
          onClick={() => {
            reset?.();
            void check();
          }}
        >
          {checking ? "Se verifică…" : "Verifică accesul"}
        </button>
      </div>
      <div className="modelPicker">
        <label htmlFor="openai-model">Model OpenAI</label>
        <select
          id="openai-model"
          disabled={busy || checking || !models.length}
          value={model}
          onChange={(e) => {
            reset?.();
            select(e.target.value);
          }}
        >
          {!model && (
            <option value="" disabled>
              Alege modelul
            </option>
          )}
          {models.map((id) => (
            <option key={id} value={id}>
              {displayModel(id)}
            </option>
          ))}
        </select>
        {model && <code>{model}</code>}
      </div>
      {message ? (
        <p role="alert">{message}</p>
      ) : (
        <small aria-live="polite">
          {checked
            ? (models.some((id) => id.startsWith("gpt-6"))
                ? "Poți alege o variantă GPT-6. Tarifele diferă în funcție de model."
                : "Proiectul nu listează nicio variantă GPT-6 acceptată de aplicație.") +
              " Verificarea nu confirmă soldul sau dreptul de generare."
            : "Apasă „Verifică accesul” pentru lista GPT-6 din proiect. Verificarea se face fără documente și fără generare."}
        </small>
      )}
    </div>
  );
}

function Preview({ id, page }: { id: string; page: number }) {
  const [src, setSrc] = useState("");
  const [failed, fail] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let url = "";
    api
      .preview(id, page, controller.signal)
      .then((blob) => {
        if (!controller.signal.aborted) {
          url = URL.createObjectURL(blob);
          setSrc(url);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) fail(true);
      });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, page]);
  if (failed)
    return (
      <p role="alert">
        Nu s-a putut afișa pagina {page}. Verifică documentul înainte de
        trimitere.
      </p>
    );
  return src ? (
    <img
      className="aiPreview"
      src={src}
      alt={"Imaginea paginii " + page + " pregătită local"}
    />
  ) : (
    <p>Se pregătește pagina {page}…</p>
  );
}

type PickerProps = {
  job: Job;
  plan: Decision;
  choice: ModelChoice;
  settings: Settings;
  budget?: Snapshot | null;
  busy: boolean;
  send: (pages: number[]) => void;
  expandOnMount?: boolean;
};
export function PagePicker({
  job,
  plan,
  choice,
  settings,
  budget,
  busy,
  send,
  expandOnMount = false,
}: PickerProps) {
  const [approved, approve] = useState(false);
  const [preview, see] = useState(false);
  const available = plan.pages.filter(
    (p) => !job.draft?.orders.some((o) => o.pages.includes(p)),
  );
  const [pages, choose] = useState<number[]>(available.slice(0, 1));
  const [expanded, expand] = useState(
    expandOnMount || job.status !== "review" || !!job.error_code,
  );
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (expandOnMount) {
      panel.current?.focus({ preventScroll: true });
      panel.current?.scrollIntoView({ block: "start" });
    }
  }, [expandOnMount]);
  const max = settings.openai_max_pages!;
  const pool = budget?.pools.find((p) => p.group === plan.group);
  const ready =
    settings.openai_configured &&
    pool &&
    pool.state !== "blocked" &&
    !!choice.model &&
    !choice.checking &&
    pages.length > 0 &&
    pages.every((p) => available.includes(p));
  if (!available.length) return null;
  if (!expanded)
    return (
      <button className="extend" onClick={() => expand(true)}>
        Analizează alte pagini ·{" "}
        {available.length === 1
          ? "1 disponibilă"
          : available.length + " disponibile"}
      </button>
    );
  return (
    <div className="aiPlan" ref={panel} tabIndex={-1}>
      <h2>
        <Sparkles />
        Pagini pentru OpenAI
      </h2>
      <p>
        Alege până la {max} pagini odată. Selectează împreună paginile aceluiași
        order. Pentru primul test, alege o pagină cu un order complet.
      </p>
      <div className="aiPages" role="group" aria-label="Pagini pentru OpenAI">
        {available.map((n) => (
          <button
            key={n}
            aria-label={"Pagina " + n}
            aria-pressed={pages.includes(n)}
            disabled={busy || (!pages.includes(n) && pages.length >= max)}
            onClick={() => {
              choose(
                pages.includes(n)
                  ? pages.filter((p) => p !== n)
                  : [...pages, n].sort((a, b) => a - b),
              );
              approve(false);
              see(false);
            }}
          >
            {n}
          </button>
        ))}
      </div>
      <div className="aiLine">
        <strong>
          {pages.length ? "Pag. " + pages.join(", ") : "Nicio pagină selectată"}
        </strong>
        <button
          disabled={!pages.length || busy}
          aria-expanded={preview}
          onClick={() => see(!preview)}
        >
          {preview ? <X /> : <Eye />}
          {preview ? "Închide previzualizarea" : "Vezi imaginile"}
        </button>
      </div>
      {preview && pages.map((n) => <Preview key={n} id={job.id} page={n} />)}
      <Access
        settings={settings}
        choice={choice}
        busy={busy}
        reset={() => approve(false)}
      />
      <div className="aiInfo">
        <b>
          {plan.group === "advanced" ? "Avansat" : "Standard"} · plafon local
        </b>
        <small>
          Pentru antete, scris de mână și instrucțiuni. Limită de răspuns ·{" "}
          {fmt(plan.max_output_tokens)} tokeni.
        </small>
        <p>
          OpenAI primește imaginile integrale ale paginilor alese pentru
          numărarea tokenilor și apoi pentru recunoaștere, dacă bugetul permite.
          Tot ce este vizibil pe ele va fi transmis.
        </p>
        <small>
          Cerem ca OpenAI să nu salveze răspunsul (store=false). Se aplică în
          continuare politica de păstrare a datelor din proiectul tău.
        </small>
      </div>
      {!pool && <p role="alert">Buget indisponibil. Trimiterea este oprită.</p>}
      {pool?.state === "blocked" && <p role="alert">{errors.DAILY_LIMIT}</p>}
      {job.error_code && (
        <p className="pendingPages">
          Nu am reluat automat cererea. O nouă trimitere poate genera costuri
          suplimentare.
        </p>
      )}
      <label className="aiConsent">
        <input
          type="checkbox"
          checked={approved}
          disabled={busy || !ready}
          onChange={(e) => approve(e.target.checked)}
        />
        Am dreptul să trimit aceste pagini la OpenAI, am verificat că proiectul
        este privat și fără partajare voluntară și accept posibilul cost API.
      </label>
      <button
        className="primary"
        disabled={busy || !approved || !ready}
        onClick={() => {
          if (!ready || !approved || busy) return;
          approve(false);
          send(pages);
        }}
      >
        <Send />
        Trimite la OpenAI ·{" "}
        {pages.length === 1 ? "1 pagină" : pages.length + " pagini"}
      </button>
    </div>
  );
}

export function Consumption({ job }: { job?: Job }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const batches = job?.openai_batches ?? [];
  const total = job?.usage?.total_tokens;
  const processing = job?.status === "processing";
  const incomplete = batches.some((batch) => !batch.usage);
  const failed = batches.some((batch) => batch.error_code);
  return (
    <div className="consumption">
      <button
        type="button"
        aria-haspopup="dialog"
        onClick={() => dialog.current?.showModal()}
      >
        <ChartColumn aria-hidden="true" /> Consum de tokeni
      </button>
      {processing ? (
        <small>Se procesează paginile…</small>
      ) : failed || incomplete ? (
        <small className="usageWarning">
          {failed && "Există cereri nereușite. "}
          {incomplete &&
            (total == null
              ? "Fără consum raportat."
              : "Consum raportat parțial.")}
        </small>
      ) : null}
      <dialog
        className="usageDialog"
        ref={dialog}
        aria-labelledby="usageTitle"
        onClick={(event) => {
          if (event.target === event.currentTarget) event.currentTarget.close();
        }}
      >
        <div>
          <div className="aiLine">
            <h2 id="usageTitle">Consum raportat de OpenAI</h2>
            <button type="button" onClick={() => dialog.current?.close()}>
              <X aria-hidden="true" /> Închide
            </button>
          </div>
          <p>
            Consumul importului curent, separat de estimarea bugetului zilnic.
          </p>
          {processing && <p>Se procesează paginile…</p>}
          {job?.error_code && (
            <p className="usageWarning">{describeError(job.error_code)}</p>
          )}
          <div className="aiUsage">
            <div className="aiLine">
              <b>Total raportat</b>
              <strong>
                {total != null
                  ? fmt(total) + " tokeni"
                  : job?.usage
                    ? "Total indisponibil"
                    : "Fără consum raportat"}
              </strong>
            </div>
            {batches.map((batch, i) => (
              <div key={i}>
                <small>
                  Pag. {batch.pages.join(", ")} · {batch.model}
                  {batch.error_code && (
                    <span className="usageWarning"> · Nereușit</span>
                  )}
                </small>
                {batch.usage ? (
                  <small>
                    {batch.usage.group &&
                      (batch.usage.group === "advanced"
                        ? "Avansat · "
                        : "Standard · ")}
                    {fmt(batch.usage.input_tokens)} intrare ·{" "}
                    {fmt(batch.usage.output_tokens)} ieșire ·{" "}
                    {batch.usage.total_tokens == null
                      ? "Total indisponibil"
                      : fmt(batch.usage.total_tokens) + " total"}
                  </small>
                ) : (
                  <small>
                    {processing && i === batches.length - 1
                      ? "În curs…"
                      : "Fără consum raportat"}
                  </small>
                )}
              </div>
            ))}
          </div>
          {incomplete && !processing && (
            <p className="usageWarning">
              Lipsa unui raport de consum nu garantează că cererea a fost
              gratuită.
            </p>
          )}
        </div>
      </dialog>
    </div>
  );
}
