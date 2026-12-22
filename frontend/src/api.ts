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
  group_id: number | null;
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
  dual_lot: boolean;
  consumption_unit: string;
  material_unit: string;
  package_unit: string;
  consumption_per_material_unit: number;
  material_units_per_package: number;
  lead_time_days: number | null;
  notes: string;
  active: boolean;
}

export interface AssaySetItem {
  role: string;
  article_id: number;
  article_no: string;
  article_name: string;
}

export interface RoleChange {
  role: string;
  old_article_id: number | null;
  new_article_id: number | null;
}

export interface AssaySet {
  id: number;
  code: string;
  assay_id: number;
  assay_code: string;
  device_type: string;
  active: boolean;
  version: number;
  items: AssaySetItem[];
  changes: RoleChange[];
}

export interface SetImpact {
  study_id: number;
  code: string;
  status: string;
  owner: string;
  roles: string[];
  conflicts: { open_order_lines: number; assigned_units: number; consumed_units: number };
  can_apply: boolean;
}

export interface DeviceType {
  device_type: string;
  assay_ids: number[];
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
  id_prefix: string;
  run_defaults: Partial<Record<RunNumberField, number>>;
  run_plan: Run[];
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

export type Run = Record<RunTextField, string> & Record<RunNumberField, number | null> & { run_group_id?: string };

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
  start_condition: "full" | "per_run";
  assay_code: string | null;
  group_code: string | null;
  owner: string;
  status: string;
  planned_start: string | null;
  archived_at: string | null;
  material_status: string;
  start_ready: boolean;
  runs: number;
  determinations: number;
  version: number;
}

export interface StudyFilterOption {
  id: number;
  code: string;
  assay_code: string | null;
  assay_name: string | null;
}

export interface StudyFilterOptions {
  studies: StudyFilterOption[];
  owners: string[];
  device_types: string[];
}

export interface Kpis {
  studies: number;
  ready_to_start: number;
  running: number;
  archived: number;
  by_status: Record<string, number>;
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
  lot_binding: Record<string, string>;
}

export interface ReadinessLine {
  article_no: string;
  article_name: string;
  device_type: string;
  plan_lot: string;
  required_units: number;
  assigned_units: number;
  consumed_units: number;
  unusable_units: number;
  open_order_units: number;
  missing_units: number;
  material_unit: string;
}

export interface Readiness {
  condition: "full" | "per_run";
  evaluated: boolean;
  ready: boolean;
  has_requirements: boolean;
  fully_covered: boolean;
  blockers: string[];
  lines: ReadinessLine[];
  next_run: { run_id: string; covered: boolean; lines: ReadinessLine[] } | null;
}

export interface ReservableBatch {
  id: number;
  label: string;
  expiry_date: string;
  locations: string[];
  free_units: number;
}

export interface ReservationLine extends ReadinessLine {
  article_id: number;
  free_units: number;
  uncovered_after_orders: number;
  batches: ReservableBatch[];
}

export interface StockBatch {
  id: number;
  article_id: number;
  article_no: string;
  article_name: string;
  lot_fr: string | null;
  lot_ua: string | null;
  label: string;
  dual_lot: boolean;
  expiry_date: string;
  expired: boolean;
  days_to_expiry: number;
  bulk_manufacture_date: string | null;
  dates_source: string;
  material_unit: string;
  package_unit: string;
  units_per_package: number;
  consumption_unit: string;
  physical: number;
  assigned: number;
  consumed: number;
  category: string;
  free: number;
  free_usable: number;
  physical_packages: number;
  free_packages: number;
  physical_consumption: number;
  assignments: { study_id: number; study_code: string; plan_lot: string; device_type: string; units: number }[];
}

export interface StockMovement {
  id: number;
  ts: string;
  actor: string;
  kind: string;
  delta_physical: number;
  delta_assigned: number;
  study_code: string | null;
  plan_lot: string;
  device_type: string;
  order_line_id: number | null;
  reverses_id: number | null;
  reversed: boolean;
  reason: string;
}

export interface StockBatchDetail extends StockBatch {
  locations: string[];
  movements: StockMovement[];
}

export interface StockKpis {
  batches: number;
  expired: number;
  expiring_30: number;
  expiring_60: number;
  expiring_90: number;
  with_free_usable_stock: number;
  assigned_batches: number;
}

export interface DeliveryListItem {
  id: number;
  delivery_no: string;
  delivered_on: string;
  reference: string;
  received_by: string;
  positions: number;
  articles: string[];
}

export interface DeliveryDetail {
  id: number;
  delivery_no: string;
  delivered_on: string;
  reference: string;
  comment: string;
  received_by: string;
  lines: {
    id: number;
    article_no: string;
    article_name: string;
    lot: string;
    expiry_date: string;
    bulk_manufacture_date: string | null;
    quantity: number;
    unit: string;
    material_units: number;
    location: string;
    allocations: { study_code: string; plan_lot: string; device_type: string; units: number; reversed: boolean }[];
  }[];
}

export interface Suggestions {
  units: string[];
  dual_lot: boolean;
  lines: {
    order_line_id: number;
    order_no: string;
    study_code: string;
    device_type: string;
    plan_lot: string;
    unit: string;
    ordered_quantity: number;
    open_quantity: number;
    needed_by: string | null;
    bound_lot: string | null;
  }[];
}

export interface ImportSummary {
  id: number;
  filename: string;
  form_no: string | null;
  uploaded_by: string;
  uploaded_at: string;
  rows: number;
  open_rows: number;
  booked_rows: number;
  ignored_rows: number;
}

export interface ImportIssue {
  field: string;
  code: string;
}

export interface ImportCandidate {
  order_line_id: number;
  order_no: string;
  study_code: string;
  plan_lot: string;
  device_type: string;
  needed_by: string | null;
  bound_lot: string | null;
  open_quantity: number | null;
  proposed: number | null;
  allocated: number | null;
}

export type ImportData = Record<
  "article_no" | "lot_fr" | "lot_ua" | "quantity" | "unit" | "delivered_on" | "expiry_date" | "bulk_manufacture_date" | "location" | "reference",
  string
>;

export interface ImportRow {
  id: number;
  row_no: number;
  status: "open" | "booked" | "ignored";
  source: Record<string, string>;
  data: ImportData;
  position: { form_no: string; pos_no: number; order_no: string; study_code: string; plan_lot: string; device_type: string; unit: string } | null;
  article: { id: number; article_no: string; name: string; dual_lot: boolean; units: string[] } | null;
  issues: ImportIssue[];
  ready: boolean;
  needs_confirmation: boolean;
  confirmed: boolean;
  confirmed_by: string;
  candidates: ImportCandidate[];
  surplus: number | null;
  delivery_no: string | null;
}

export interface ImportDetail extends ImportSummary {
  items: ImportRow[];
  deliveries?: { id: number; delivery_no: string }[];
}

export interface OpenAssignment {
  kind: "delivery" | "result";
  import_id: number;
  filename: string;
  uploaded_at: string;
  uploaded_by: string;
  row_id: number;
  ref: string;
  run_id: string;
  value: string;
  study_id: number | null;
  study_code: string;
  missing: string[];
  issues: string[];
  ready: boolean;
}

export interface OpenAssignments {
  items: OpenAssignment[];
  kpis: { open_rows: number; incomplete: number; ready: number; delivery_imports: number; result_imports: number };
  missing_types: string[];
}

export interface ResultImportSummary {
  id: number;
  filename: string;
  study_code: string;
  uploaded_by: string;
  uploaded_at: string;
  rows: number;
  open_rows: number;
  booked_rows: number;
  ignored_rows: number;
}

export interface StudyOption {
  id: number;
  code: string;
  status: string;
  assay: string | null;
  runs: { run_id: string; plan_lot: string; device_type: string; instrument: string }[];
}

export interface ResultRow {
  id: number;
  seq: number;
  status: "open" | "booked" | "ignored";
  study_id: number | null;
  run_id: string;
  source: Record<string, string>;
  flags: string[];
  determination: string | null;
  issues: { code: string; [key: string]: unknown }[];
  ready: boolean;
  consumption: { article_no: string; article_name: string; lot: string; units: number; amount: number; consumption_unit: string }[];
  booked_by: string;
  booked_at: string | null;
}

export interface ResultImportDetail {
  id: number;
  filename: string;
  file_format: string;
  uploaded_by: string;
  uploaded_at: string;
  study_id: number;
  study_code: string;
  meta: Record<string, string>;
  counts: { rows: number; open: number; booked: number; ignored: number; ready: number; by_type: Record<string, number> };
  overrides: Record<string, Record<string, string>>;
  unresolved: {
    test: { code: string; count: number }[];
    type: { code: string; count: number }[];
    lot: { article_id: number; article_no: string; lot: string; count: number; options: { batch_id: number; label: string }[] }[];
  };
  stock: {
    article_no: string; lot: string; study_code: string; plan_lot: string; device_type: string;
    needed: number; assigned: number; auto_assign: number; ok: boolean;
  }[];
  studies: StudyOption[];
  rows: ResultRow[];
  movements?: number;
}

export interface ResultMapping {
  id: number;
  kind: string;
  code: string;
  value: string;
  created_by: string;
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

export interface ProposalStudy {
  id: number;
  code: string;
  status: string;
  owner: string;
  planned_start: string | null;
  orderable: boolean;
  reason: string | null;
  issues: { code: string; ref: string; field: string; blocking: boolean }[];
}

export interface ProposalLine {
  study_id: number;
  study_code: string;
  article_id: number;
  article_no: string;
  article_name: string;
  role: string;
  device_type: string;
  plan_lot: string;
  quantity_unit: string;
  demand_quantity: number;
  covered_quantity: number;
  calculated_quantity: number;
  buffered_consumption: number;
  dead_volume_added: number;
  consumption_unit: string;
  liters: number | null;
  needed_by: string | null;
  lead_time_days: number | null;
  order_by: string | null;
}

export interface ArticleTotal {
  article_no: string;
  article_name: string;
  quantity_unit: string;
  quantity: number;
  liters: number | null;
  studies: string[];
}

export interface Proposal {
  studies: ProposalStudy[];
  lines: ProposalLine[];
  articles: ArticleTotal[];
}

export interface OrderLine {
  id: number;
  study_id: number;
  study_code: string;
  article_no: string;
  article_name: string;
  device_type: string;
  plan_lot: string;
  quantity_unit: string;
  demand_quantity: number;
  covered_quantity: number;
  calculated_quantity: number;
  manual_quantity: number | null;
  ordered_quantity: number;
  delivered_quantity: number;
  open_quantity: number;
  closed: boolean;
  closed_reason: string;
  shortfall: number;
  needed_by: string | null;
  lead_time_days: number | null;
  order_by: string | null;
  overdue: boolean;
  notes: string;
}

export interface Order {
  id: number;
  order_no: string;
  external_ref: string;
  kind: "initial" | "follow_up";
  status: "draft" | "form_filled" | "form_sent";
  comment: string;
  created_by: string;
  created_at: string;
  sent_at: string | null;
  sent_by: string;
  studies: string[];
  delivery_state: "not_sent" | "open" | "partial" | "complete";
  lines: OrderLine[];
  study_totals: { study_code: string; article_no: string; device_type: string; quantity_unit: string; calculated: number; ordered: number }[];
  articles: ArticleTotal[];
  notify_owners: string[];
}

export interface OrderListItem {
  id: number;
  order_no: string;
  external_ref: string;
  kind: "initial" | "follow_up";
  status: string;
  studies: string[];
  lines: number;
  created_by: string;
  created_at: string;
  sent_at: string | null;
  open_lines: number;
  next_needed_by: string | null;
  overdue_lines: number;
}

export interface OrderKpis {
  orders: number;
  drafts: number;
  open_orders: number;
  open_positions: number;
  overdue_positions: number;
}

export interface Study {
  id: number;
  code: string;
  template: {
    id: number; name: string; version: number; start_condition: "full" | "per_run"; parameters: TemplateParam[];
    run_defaults: Partial<Record<RunNumberField, number>>;
  };
  assay_id: number | null;
  group_id: number | null;
  owner: string;
  planned_start: string | null;
  comment: string;
  parameters: Record<string, string | number | boolean | null>;
  status: string;
  version: number;
  archived_at: string | null;
  archive_visible_until: string | null;
  readiness: Readiness;
  material_status: "none" | "ordered" | "partial" | "complete";
  start_ready: boolean;
  runs: Run[];
  materials: Material[];
  totals: Totals;
  totals_by_device_type: Record<string, Totals>;
  issues: Issue[];
  warnings: Issue[];
  closing_blockers?: ({ result_rows: number } | { order_line_id: number; article_no: string; plan_lot: string; open_units: number })[];
  actions: {
    can_edit: boolean;
    can_delete: boolean;
    can_copy: boolean;
    can_reopen: boolean;
    status_transitions: { to: string; reason_required: boolean }[];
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
