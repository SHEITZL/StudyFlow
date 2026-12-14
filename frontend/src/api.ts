export class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(detail);
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const res = await fetch(`/api${path}`, { ...init, headers });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      const d = body.detail;
      detail = typeof d === "string" ? d : typeof d?.message === "string" ? d.message : JSON.stringify(d);
    } catch {
      /* Antwort ohne JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const send = <T>(method: string, path: string, body?: unknown) =>
  api<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export interface User {
  id: number;
  username: string;
  display_name: string;
  role: "admin" | "superuser" | "user";
  active: boolean;
}

export interface Me {
  user: User;
  permissions: Record<string, "yes" | "no" | "conditional">;
}

export interface Article {
  id: number;
  article_no: string;
  name: string;
  category: string;
  platform: string;
  is_placeholder: boolean;
  is_semi_finished: boolean;
  consumption_unit: string;
  material_unit: string;
  package_unit: string;
  consumption_per_material_unit: number;
  material_units_per_package: number;
  lead_time_days: number | null;
  notes: string;
  active: boolean;
}

export interface AssaySet {
  id: number;
  code: string;
  assay_id: number;
  assay_code: string;
  device_type: string;
  active: boolean;
  items: { role: string; article_id: number; article_no: string; article_name: string }[];
}

export interface Assay {
  id: number;
  code: string;
  name: string;
  active: boolean;
}

export interface Group {
  id: number;
  code: string;
  name: string;
  active: boolean;
}

export type ParamType = "int" | "decimal" | "text" | "bool" | "choice" | "date";
export type ParamEffect = "none" | "general_buffer_pct" | "sample_diluent_ul" | "rounding_level" | "round_to";

export interface TemplateParam {
  key: string;
  label: string;
  datatype: ParamType;
  unit: string;
  default_value: string | null;
  choices: string[] | null;
  effect: ParamEffect;
}

export interface Template {
  id: number;
  name: string;
  description: string;
  start_condition: "full" | "per_run";
  version: number;
  active: boolean;
  parameters: TemplateParam[];
}

export type RunNumberField =
  | "samples" | "sample_replicates" | "pos_controls" | "pos_replicates" | "neg_controls" | "neg_replicates"
  | "calib_curves" | "calib_points" | "calib_replicates" | "curve_controls" | "cc_replicates";
export type RunTextField = "run_id" | "block_id" | "plan_lot" | "timepoint" | "condition" | "instrument" | "device_type";

export type Run = Record<RunTextField, string> & Record<RunNumberField, number | null>;

export interface Totals {
  samples: number;
  positive_controls: number;
  negative_controls: number;
  calibrator: number;
  curve_controls: number;
  total: number;
}

export interface Issue {
  code: string;
  ref: string;
  field: string;
}

export interface StudySummary {
  id: number;
  code: string;
  template_name: string;
  assay_code: string | null;
  group_code: string | null;
  owner: string;
  status: string;
  planned_start: string | null;
  runs: number;
  determinations: number;
  version: number;
}

export interface Material {
  article_id: number;
  article_no?: string;
  article_name?: string;
  role: string;
  device_type: string;
  material_buffer_pct: number;
  source: string;
  dead_volume_amount: number | null;
  dead_volume_unit: string;
  dead_volume_scope: string;
  dead_volume_included: boolean;
  whole_unit_mode: string;
  whole_unit_scope: string;
  whole_unit_type: string;
  whole_unit_count: number;
}

export interface DemandLot {
  plan_lot: string;
  base_consumption: number;
  buffered_consumption: number;
  dead_volume_added: number;
  material_units: number;
  packages: number;
  quantity: number;
}

export interface DemandLine {
  article_no: string;
  name: string;
  role: string;
  device_type: string;
  complete: boolean;
  quantity_unit: string;
  quantity: number;
  material_units: number;
  packages: number;
  lots: DemandLot[];
}

export interface Demand {
  complete: boolean;
  issues: { code: string; ref: string; field: string; blocking: boolean }[];
  lines: DemandLine[];
}

export interface MaterialProposal {
  device_type: string;
  sets: { code: string; items: { role: string; article_id: number; article_no: string; article_name: string }[] }[];
}

export interface Study {
  id: number;
  code: string;
  template: { id: number; name: string; version: number; start_condition: "full" | "per_run"; parameters: TemplateParam[] };
  assay_id: number | null;
  group_id: number | null;
  owner: string;
  planned_start: string | null;
  comment: string;
  parameters: Record<string, string | number | boolean | null>;
  status: string;
  version: number;
  runs: Run[];
  materials: Material[];
  totals: Totals;
  totals_by_device_type: Record<string, Totals>;
  issues: Issue[];
  actions: {
    can_edit: boolean;
    can_delete: boolean;
    can_copy: boolean;
    status_transitions: string[];
    can_view_versions: boolean;
  };
}

export interface VersionEntry {
  version: number;
  ts: string;
  actor: string;
  reason: string;
}

export interface StatusEvent {
  ts: string;
  actor: string;
  from: string | null;
  to: string;
  study_version: number;
  reason: string;
}

export interface AuditEntry {
  id: number;
  ts: string;
  actor: string;
  action: string;
  entity_type: string;
  entity_id: string;
  old_value: Record<string, unknown> | null;
  new_value: Record<string, unknown> | null;
  reason: string;
}
