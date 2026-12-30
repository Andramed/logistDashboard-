// Generat cu python generate_types.py din contract/openapi.json.

export interface Action {
  origin: "corner" | "upper_left" | "body" | "unknown";
  note: Reading;
  kind: "parking" | "dostavka" | "zagruzka" | "check" | "loading" | "delivery" | "start" | "trailer_swap" | "unload_reload" | "other" | "unknown";
  date: Reading;
  time: Reading;
  time_to: Reading;
  time_role: "appointment" | "arrival" | "eta" | "actual" | "check" | "start" | "deadline" | "unknown";
  stop_index: number | null;
}

export interface ActionDraft {
  origin: "corner" | "upper_left" | "body" | "unknown";
  note: string | null;
  kind: "parking" | "dostavka" | "zagruzka" | "check" | "loading" | "delivery" | "start" | "trailer_swap" | "unload_reload" | "other" | "unknown";
  date: string | null;
  time: string | null;
  time_to: string | null;
  time_role: "appointment" | "arrival" | "eta" | "actual" | "check" | "start" | "deadline" | "unknown";
  stop_index: number | null;
}

export interface Code {
  label: string;
  reading: Reading;
}

export interface CodeDraft {
  label: string;
  reading: string | null;
}

export interface Draft {
  source_orders?: Array<Array<number>> | null;
  orders: Array<OrderDraft>;
  unassigned_notes: Array<string | null>;
  unassigned_pages: Array<number>;
}

export interface Extraction {
  orders: Array<Order>;
  unassigned_notes: Array<Reading>;
  unassigned_pages: Array<number>;
}

export interface Issue {
  path: string;
  code: string;
  level: "block" | "review";
  message: string;
}

export interface OcrPage {
  page: number;
  rotation: number;
  status: "review" | "failed";
  template: "DKV_KOITO" | "DKV_DENSO" | "KRCD" | "PCD" | "DDV" | "DHL" | "GEFCO_24PLUS" | "GEFCO_DOURGES" | "DAS1_LESQUIN" | "CAP10_TRADISA" | "DDP30_ONCD" | "UNKNOWN";
  text: string;
  languages: Array<string>;
}

export interface OpenAIBatch {
  pages: Array<number>;
  model: string;
  prompt_version: string;
  usage?: Usage | null;
  error_code?: string | null;
}

export interface Operation {
  order_index: number;
  company: string | null;
  fleet_number: string | null;
  line_number: string | null;
  trailers: Array<TrailerNumber>;
  current_trailer: string | null;
  next_trailer: string | null;
  tour_trailer: string | null;
  priority_source: "corner" | "review";
  suppressed_action_indices: Array<number>;
  stop_times_suppressed: boolean;
  dkv_dispatch?: boolean;
  stages: Array<Stage>;
}

export interface Order {
  template: "DKV_KOITO" | "DKV_DENSO" | "KRCD" | "PCD" | "DDV" | "DHL" | "GEFCO_24PLUS" | "GEFCO_DOURGES" | "DAS1_LESQUIN" | "CAP10_TRADISA" | "DDP30_ONCD" | "UNKNOWN";
  header_codes: Array<Code>;
  actions: Array<Action>;
  pages: Array<number>;
  order_ref: Reading;
  route: Reading;
  truck: Reading;
  trailer: Reading;
  references: Array<Reading>;
  stops: Array<Stop>;
  notes: Array<Reading>;
}

export interface OrderDraft {
  decision: "pending" | "include" | "exclude";
  template: "DKV_KOITO" | "DKV_DENSO" | "KRCD" | "PCD" | "DDV" | "DHL" | "GEFCO_24PLUS" | "GEFCO_DOURGES" | "DAS1_LESQUIN" | "CAP10_TRADISA" | "DDP30_ONCD" | "UNKNOWN";
  header_codes: Array<CodeDraft>;
  actions: Array<ActionDraft>;
  pages: Array<number>;
  order_ref: string | null;
  route: string | null;
  truck: string | null;
  trailer: string | null;
  references: Array<string | null>;
  stops: Array<StopDraft>;
  notes: Array<string | null>;
}

export interface Reading {
  raw: string | null;
  value: string | null;
  page: number | null;
  source: "printed" | "handwritten" | "mixed" | "unknown";
  quality: "clear" | "uncertain" | "illegible" | "missing";
}

export interface Stage {
  action_index: number;
  task: "parking" | "dostavka" | "zagruzka" | "check" | "loading" | "delivery" | "start" | "trailer_swap" | "unload_reload" | "other" | "unknown";
  date: string | null;
  time: string | null;
  time_to: string | null;
  time_role: "appointment" | "arrival" | "eta" | "actual" | "check" | "start" | "deadline" | "unknown";
  load_state: "loaded" | "empty" | "unknown";
  destination: string | null;
  destination_type: "loading_point" | "delivery_point" | null;
  source_stop_index?: number | null;
  needs_stage_check: boolean;
}

export interface Stop {
  kind: "start" | "unload_reload" | "delivery" | "loading" | "unloading" | "driver_change" | "parking" | "trailer_drop" | "trailer_pickup" | "trailer_swap" | "other" | "unknown";
  site: Reading;
  date: Reading;
  time_from: Reading;
  time_to: Reading;
}

export interface StopDraft {
  arrival_role?: "arrival" | "eta" | "deadline" | null;
  kind: "start" | "unload_reload" | "delivery" | "loading" | "unloading" | "driver_change" | "parking" | "trailer_drop" | "trailer_pickup" | "trailer_swap" | "other" | "unknown";
  site: string | null;
  date: string | null;
  time_from: string | null;
  time_to: string | null;
}

export interface TrailerNumber {
  label: string;
  number: string | null;
  role: "current" | "next" | "tour";
}

export interface Usage {
  model?: string | null;
  group?: "standard" | "advanced" | null;
  total_tokens?: number | null;
  input_tokens: number;
  output_tokens: number;
}

export interface Job {
  openai_batches?: Array<OpenAIBatch>;
  ocr_pages?: Array<OcrPage> | null;
  id: string;
  status: "uploaded" | "processing" | "review" | "failed" | "confirmed";
  revision: number;
  page_count: number;
  mode: "demo" | "openai_test" | "private" | "local_review";
  extraction: Extraction | null;
  draft: Draft | null;
  issues: Array<Issue>;
  error_code: string | null;
  usage: Usage | null;
  saved_ids: Array<string>;
  operations: Array<Operation>;
}

export interface Settings {
  openai_configured?: boolean;
  openai_model?: string | null;
  openai_models?: Array<string> | null;
  openai_max_pages?: number;
  local_ocr?: boolean;
  mode: "demo" | "openai_test" | "private";
  max_bytes: number;
  max_pages: number;
  external_processing: boolean;
  may_incur_cost: boolean;
}

export interface Start {
  model?: string | null;
  pages?: Array<number> | null;
  revision: number;
  approve_external: boolean;
}

export interface Update {
  revision: number;
  draft: Draft;
}

export interface Confirm {
  revision: number;
  checked_orders: Array<number>;
  accept_warnings: boolean;
}

export interface Problem {
  code: string;
  message: string;
  issues: Array<Issue>;
}

export interface Pool {
  group: "standard" | "advanced";
  models: Array<string>;
  daily_quota: number;
  local_cap: number;
  input_tokens: number;
  output_tokens: number;
  reserved: number;
  other_usage: number;
  available: number;
  state: "ok" | "warning" | "blocked";
}

export interface Snapshot {
  day_utc: string;
  reset_at: string;
  profile: string;
  toyota_percent: number;
  max_request_tokens: number;
  provider_verified: boolean;
  pools: Array<Pool>;
}

export interface Decision {
  pages: Array<number>;
  order_indices: Array<number>;
  tier: "local" | "mini" | "full" | "review";
  model: string | null;
  group: "standard" | "advanced" | null;
  max_output_tokens: number;
  reasons: Array<string>;
}

export interface Plan {
  basis: "original_ocr" | "selected_pages";
  external_call: boolean;
  items: Array<Decision>;
}

export interface OpenAIAccess {
  model: string | null;
  models: Array<string>;
}

export interface VehicleMatch {
  kind: "truck" | "trailer";
  header_index: number | null;
  observed: string | null;
  status: "known" | "new" | "conflict" | "single" | "ambiguous" | "unmatched" | "empty";
  candidates: Array<string>;
}

export interface VehicleCatalog {
  revision: number;
  order_index: number;
  enabled: boolean;
  line: string | null;
  items: Array<VehicleMatch>;
  trucks: Array<string>;
  trailers: Array<string>;
}

export interface DkvComparison {
  order_index: number;
  family: "DKV1" | "DKV5";
  task: "dostavka" | "zagruzka" | null;
  points: Array<DkvPoint>;
  reference: Array<string>;
  reference_version: number;
  observations: number;
  eligible: boolean;
  status: "unconfigured" | "match" | "different" | "reversed" | "missing" | "extra" | "sequence" | "uncertain" | "conflict";
  message: string;
}

export interface DkvPoint {
  stop_index: number;
  role: "pickup" | "delivery" | "unknown";
  site: string | null;
  uncertain: boolean;
}

export interface DkvReview {
  revision: number;
  items: Array<DkvComparison>;
}

export interface SetDkvReference {
  revision: number;
  order_index: number;
  reference_version: number;
}

export interface CompactOrder {
  order_index: number;
  eligible: boolean;
  issues: Array<Issue>;
  handwritten: number;
  new_vehicle: boolean;
  points: DkvComparison | null;
}

export interface CompactReview {
  revision: number;
  items: Array<CompactOrder>;
}

export interface ReviewedOrder {
  order_index: number;
  reference_version: number | null;
}

export interface AcceptGroup {
  revision: number;
  reviewed: Array<ReviewedOrder>;
}
