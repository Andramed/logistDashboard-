import type { Confirm, Draft, Job, Plan, Problem, Settings, Snapshot, Start, Update } from "./contract";

export const API_ROOT = "/api/v1/toyota";
const SAMPLE_SHA = "7087ff0083f44a470e6185952f61af157c09ad61d5f0f61cc6ceb90afa6d8a32";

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
    const response = await send(API_ROOT + path, {
      ...init, credentials: "same-origin", cache: "no-store", redirect: "error",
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

  function write(path: string, method: "POST" | "PUT", data: Start | Update | Confirm, signal?: AbortSignal) {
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
    job: (id: string, signal?: AbortSignal) => json<Job>(importPath(id), { signal }),
    plan: (id: string, signal?: AbortSignal) => json<Plan>(importPath(id) + "/plan", { signal }),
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
