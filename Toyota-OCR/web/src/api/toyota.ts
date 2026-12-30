import type { AcceptGroup, CompactReview, Confirm, DkvReview, Draft, Job, OpenAIAccess, Plan, Problem, SetDkvReference, Settings, Snapshot, Start, Update, VehicleCatalog } from "./contract";

export const API_ROOT = "/api/v1/toyota";
const SAMPLE_SHA = "7087ff0083f44a470e6185952f61af157c09ad61d5f0f61cc6ceb90afa6d8a32";

export type ImportMode = Exclude<Job["mode"], "openai_test">;

export function modeAllowed(s: Settings, mode: Job["mode"]) {
  const online = s.mode === "private" && s.external_processing === true &&
    s.may_incur_cost === true && !!s.openai_model && !!s.openai_max_pages;
  const offline = s.mode === "demo" && s.external_processing === false && !s.may_incur_cost;
  if (!online && !offline) return false;
  return mode === "demo" || (mode === "local_review" && !!s.local_ocr) ||
    (mode === "private" && online);
}

export function analyzedPages(job: Job): Set<number> {
  return new Set(job.openai_batches?.flatMap((b) => b.error_code != null ? [] :
    b.pages.filter(p => Number.isInteger(p) && p >= 1 && p <= job.page_count)));
}

export function modeName(mode: Job["mode"]) {
  if (mode === "private") return "OpenAI · ordere";
  return mode === "local_review" ? "OCR local · Windows" : "Demo · date fictive";
}

export class ToyotaError extends Error {
  status: number;
  problem: Problem;

  constructor(status: number, problem: Problem) {
    super(problem.message);
    this.name = "ToyotaError";
    this.status = status;
    this.problem = problem;
  }
}

function failure(status: number, code: string, message: string): ToyotaError {
  return new ToyotaError(status, { code, message, issues: [] });
}

function importPath(id: string): string {
  if (!id || id === "." || id === ".." || /[\\/]/.test(id)) {
    throw failure(400, "INVALID_ID", "Identificator de import invalid.");
  }
  return "/imports/" + encodeURIComponent(id);
}

export async function verifyDemoPdf(pdf: Blob): Promise<void> {
  if (!pdf.size || pdf.size > 10 * 1024 * 1024) {
    throw failure(422, "DEMO_ONLY", "Alege PDF-ul de test inclus în proiect.");
  }
  const bytes = await crypto.subtle.digest("SHA-256", await pdf.arrayBuffer());
  const digest = Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2, "0")).join("");
  if (digest !== SAMPLE_SHA) {
    throw failure(422, "DEMO_ONLY", "În simulare se acceptă doar PDF-ul de test.");
  }
}

type Fetcher = (url: string, options: RequestInit) => Promise<Response>;

export function createToyotaApi(send: Fetcher = (url, options) => fetch(url, options)) {
  async function request(path: string, init: RequestInit): Promise<Response> {
    const headers = new Headers(init.headers);
    const session = typeof window === "undefined" ? null : sessionStorage.getItem("toyota.session");
    if (session) headers.set("X-Toyota-Session", session);
    const response = await send(API_ROOT + path, {
      ...init, headers, credentials: "same-origin", cache: "no-store", redirect: "error",
    });
    if (response.ok) return response;
    const result = await response.json().catch(() => null);
    if (typeof result?.code === "string" && typeof result.message === "string" && Array.isArray(result.issues)) {
      throw new ToyotaError(response.status, result);
    }
    throw failure(response.status, "HTTP_ERROR", "Serverul nu a putut procesa cererea.");
  }

  async function json<T>(path: string, init: RequestInit): Promise<T> {
    const response = await request(path, init);
    if (!response.headers.get("content-type")?.includes("application/json")) {
      throw failure(502, "INVALID_RESPONSE", "Verifică serverul local și proxy-ul /api.");
    }
    return response.json();
  }

  function write(path: string, method: "POST" | "PUT", data: Start | Update | Confirm | AcceptGroup, signal?: AbortSignal) {
    return json<Job>(path, { method, signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  }

  function recognize(id: string, revision: number, signal?: AbortSignal) {
    return write(importPath(id) + "/recognize", "POST", { revision, approve_external: false }, signal);
  }

  return {
    settings: (signal?: AbortSignal) => json<Settings>("/settings", { signal }),
    budget: (signal?: AbortSignal) => json<Snapshot>("/budget", { signal }),
    async uploadDemo(pdf: Blob, signal?: AbortSignal): Promise<Job> {
      // Fișierul se verifică în browser, înainte de orice trimitere. BE verifică din nou.
      await verifyDemoPdf(pdf);
      return json<Job>("/imports", { method: "POST", signal, body: pdf, headers: { "Content-Type": "application/pdf" } });
    },
    async uploadLocal(pdf: Blob, signal?: AbortSignal): Promise<Job> {
      if ((await pdf.slice(0, 5).text()) !== "%PDF-")
        throw failure(422, "NOT_PDF", "Alege un document PDF.");
      return json<Job>("/imports?mode=local_review", { method: "POST", signal, body: pdf, headers: { "Content-Type": "application/pdf" } });
    },
    checkOpenAI: (signal?: AbortSignal) => json<OpenAIAccess>("/openai/check", { method: "POST", signal }),
    async uploadOpenAI(pdf: Blob, signal?: AbortSignal) {
      if ((await pdf.slice(0, 5).text()) !== "%PDF-")
        throw failure(422, "NOT_PDF", "Alege un document PDF.");
      return json<Job>("/imports?mode=private", { method: "POST", signal, body: pdf, headers: { "Content-Type": "application/pdf" } });
    },
    recognizeOpenAI: (id: string, revision: number, pages: number[], model: string, signal?: AbortSignal) =>
      write(importPath(id) + "/recognize", "POST", { revision, pages, model, approve_external: true }, signal),
    job: (id: string, signal?: AbortSignal) => json<Job>(importPath(id), { signal }),
    compactReview: (id: string, signal?: AbortSignal) =>
      json<CompactReview>(importPath(id) + "/compact-review", { signal }),
    acceptGroup: (id: string, data: AcceptGroup, signal?: AbortSignal) =>
      write(importPath(id) + "/compact-review", "PUT", data, signal),
    catalog: (id: string, index: number, signal?: AbortSignal) =>
      json<VehicleCatalog>(importPath(id) + "/catalog/" + index, { signal }),
    dkvPoints: (id: string, signal?: AbortSignal) =>
      json<DkvReview>(importPath(id) + "/dkv-points", { signal }),
    setDkvReference: (id: string, data: SetDkvReference) =>
      json<DkvReview>(importPath(id) + "/dkv-points", {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
      }),
    plan: (id: string, signal?: AbortSignal, model?: string) =>
      json<Plan>(importPath(id) + "/plan" + (model ? "?model=" + encodeURIComponent(model) : ""), { signal }),
    async preview(id: string, page: number, signal?: AbortSignal) {
      const response = await request(importPath(id) + "/preview/" + page, { signal });
      if (response.headers.get("content-type")?.split(";")[0] !== "image/jpeg")
        throw failure(502, "INVALID_PREVIEW", "Nu pot citi imaginea paginii.");
      return response.blob();
    },
    async source(id: string, signal?: AbortSignal) {
      const response = await request(importPath(id) + "/source", { signal });
      if (response.headers.get("content-type")?.split(";")[0] !== "application/pdf") {
        throw failure(502, "INVALID_SOURCE", "Sursa primită nu este un PDF.");
      }
      return response.blob();
    },
    recognize,
    recognizeDemo: recognize,
    save: (id: string, revision: number, draft: Draft, signal?: AbortSignal) =>
      write(importPath(id) + "/draft", "PUT", { revision, draft }, signal),
    confirm: (id: string, data: Confirm, signal?: AbortSignal) =>
      write(importPath(id) + "/confirm", "POST", data, signal),
  };
}

export const api = createToyotaApi();

function pause(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    signal?.throwIfAborted();
    const abort = () => { clearTimeout(timer); reject(signal?.reason); };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", abort);
      resolve();
    }, ms);
    signal?.addEventListener("abort", abort, { once: true });
  });
}

// Reia numai citirea unui import deja pornit. Niciun POST nu se repetă automat.
export async function waitForReview(client: Pick<typeof api, "job">, job: Job, signal?: AbortSignal): Promise<Job> {
  let current = job;
  for (let delay = 1000; current.status === "processing"; delay = Math.min(delay * 2, 4000)) {
    await pause(delay, signal);
    current = await client.job(job.id, signal);
  }
  return current;
}
