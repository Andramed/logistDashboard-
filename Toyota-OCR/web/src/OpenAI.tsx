import { useState, useEffect } from "react";
import {
  Sparkles,
  ShieldCheck,
  Send,
  X,
  Eye,
  CheckCircle2,
} from "lucide-react";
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
    "OpenAI nu a confirmat modelul solicitat. Verifică dacă proiectul are acces la GPT-5.4.",
  SESSION_REQUIRED:
    "Redeschide aplicația folosind linkul din consola PORNESTE-OPENAI.bat.",
  OPENAI_HTTP_400:
    "OpenAI a respins cererea. Verifică formatul paginilor și încearcă o singură pagină.",
  OPENAI_HTTP_401:
    "OpenAI nu a acceptat cheia. Verifică cheia și ID-ul proiectului, apoi repornește aplicația.",
  OPENAI_HTTP_403:
    "Proiectul nu are permisiunea cerută. Verifică accesul la model și drepturile cheii.",
  OPENAI_HTTP_404:
    "Modelul nu este disponibil pentru acest proiect. Verifică accesul la GPT-5.4.",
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

export function Access({ settings }: { settings: Settings }) {
  const [status, setStatus] = useState<"idle" | "checking" | "ok" | "error">(
    "idle",
  );
  const [message, setMessage] = useState("");
  async function check() {
    if (status === "checking") return;
    setStatus("checking");
    try {
      const result = await api.checkOpenAI(AbortSignal.timeout(20000));
      if (result.model !== settings.openai_model) throw Error();
      setStatus("ok");
    } catch (e) {
      setMessage(
        describeError(
          e instanceof ToyotaError ? e.problem.code : "OPENAI_CONNECTION",
        ),
      );
      setStatus("error");
    }
  }
  if (!settings.openai_configured)
    return (
      <div className="aiInfo" role="alert">
        <b>Cheia OpenAI lipsește sau este invalidă</b>
        <p>{errors.MISSING_KEY} Păstrează cheia pe calculatorul tău.</p>
      </div>
    );
  return (
    <div className="aiInfo">
      <div className="aiLine">
        <div>
          <b>
            <ShieldCheck />
            {status === "ok"
              ? "Acces la model verificat"
              : "Cheie detectată local"}
          </b>
          <small>{settings.openai_model}</small>
        </div>
        <button disabled={status === "checking"} onClick={check}>
          {status === "checking" ? "Se verifică…" : "Verifică accesul"}
        </button>
      </div>
      {status === "error" ? (
        <p role="alert">{message}</p>
      ) : (
        <small aria-live="polite">
          {status === "ok"
            ? "OpenAI a confirmat accesul la model. Verificarea nu testează soldul sau permisiunea de generare."
            : "Verificarea contactează OpenAI fără documente și fără generare."}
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
  settings: Settings;
  budget?: Snapshot | null;
  busy: boolean;
  send: (pages: number[]) => void;
};
export function PagePicker({
  job,
  plan,
  settings,
  budget,
  busy,
  send,
}: PickerProps) {
  const [approved, approve] = useState(false);
  const [preview, see] = useState(false);
  const available = plan.pages.filter(
    (p) => !job.draft?.orders.some((o) => o.pages.includes(p)),
  );
  const [pages, choose] = useState<number[]>(available.slice(0, 1));
  const [expanded, expand] = useState(
    job.status !== "review" || !!job.error_code,
  );
  const max = settings.openai_max_pages!;
  const pool = budget?.pools.find((p) => p.group === plan.group);
  const ready =
    settings.openai_configured &&
    pool &&
    pool.state !== "blocked" &&
    plan.model === settings.openai_model &&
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
    <div className="aiPlan">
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
      <div className="aiInfo">
        <b>
          {plan.model} · {plan.group === "advanced" ? "Avansat" : "Standard"}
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
      {!settings.openai_configured && <p role="alert">{errors.MISSING_KEY}</p>}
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

export function Consumption({ job }: { job: Job }) {
  if (!job.openai_batches?.length || job.status === "processing") return null;
  return (
    <div className="aiUsage">
      {job.usage && (
        <div className="aiLine">
          <b>
            <CheckCircle2 />
            Consum raportat de OpenAI
          </b>
          <strong>{fmt(job.usage.total_tokens!)} tokeni</strong>
        </div>
      )}
      {job.openai_batches.map((batch, i) => (
        <div key={i}>
          <small>
            Pag. {batch.pages.join(", ")} · {batch.model}{" "}
            {batch.error_code && "· Nereușit"}
          </small>
          {batch.usage ? (
            <small>
              {batch.usage.group === "advanced" ? "Avansat" : "Standard"} ·{" "}
              {fmt(batch.usage.input_tokens)} intrare ·{" "}
              {fmt(batch.usage.output_tokens)} ieșire ·{" "}
              {fmt(batch.usage.total_tokens!)} total
            </small>
          ) : (
            <small>Fără consum raportat</small>
          )}
        </div>
      ))}
    </div>
  );
}
