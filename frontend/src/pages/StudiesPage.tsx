import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { send, type Assay, type Group, type Kpis, type StudyFilterOptions, type StudySummary, type Template } from "../api";
import { useCan, useMe, usePrivileged } from "../auth";
import { useI18n } from "../i18n";
import StudyFilterPicker from "../components/StudyFilterPicker";
import { useFetch } from "../useFetch";

const STATUSES = ["draft", "design_done", "ordered", "materials_available", "running", "done"] as const;

const NO_FILTER = {
  study_id: "", status: "", group_id: "", owner: "", template_id: "", assay_id: "", device_type: "",
  archive: "active", start_from: "", start_to: "", start_condition: "", material_status: "", ready: "",
};
type Filters = typeof NO_FILTER;

function toQuery(f: Filters): string {
  const p = new URLSearchParams();
  Object.entries(f).forEach(([k, v]) => v && p.set(k, v));
  return p.toString();
}

function filterOptionsPath({ status, archive }: Filters): string {
  const scope = new URLSearchParams(status ? { status } : { archive });
  return `/studies/filter-options?${scope}`;
}

export default function StudiesPage() {
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const canCreate = useCan("RM-05");
  const me = useMe().user;
  const [search] = useSearchParams();
  // Vorfilter: Gruppe aus der Übersicht (?group=…, "all" = alle), sonst die Standardgruppe des Benutzers
  const [filters, setFilters] = useState<Filters>(() => {
    const g = search.get("group");
    return { ...NO_FILTER, group_id: g === "all" ? "" : (g ?? (me.group_id ? String(me.group_id) : "")) };
  });
  const set = (patch: Partial<Filters>) => setFilters((current) => ({ ...current, ...patch }));
  const query = toQuery(filters);
  const listPath = `/studies?${query}`;
  const kpiPath = `/studies/summary?${query}`;
  const list = useFetch<StudySummary[]>(listPath);
  const summary = useFetch<Kpis>(kpiPath);
  const data = list.dataPath === listPath ? list.data : null;
  const kpis = summary.dataPath === kpiPath ? summary.data : null;
  const optionsPath = filterOptionsPath(filters);
  const filterOptions = useFetch<StudyFilterOptions>(optionsPath);
  const options = filterOptions.dataPath === optionsPath ? filterOptions.data : null;
  const groups = useFetch<Group[]>("/groups");
  const templates = useFetch<Template[]>("/templates");
  const assays = useFetch<Assay[]>("/assays");

  useEffect(() => {
    if (!options) return;
    setFilters((current) => {
      if (filterOptionsPath(current) !== optionsPath) return current;
      const study_id = options.studies.some((study) => String(study.id) === current.study_id) ? current.study_id : "";
      const owner = options.owners.includes(current.owner) ? current.owner : "";
      const device_type = options.device_types.includes(current.device_type) ? current.device_type : "";
      return study_id === current.study_id && owner === current.owner && device_type === current.device_type
        ? current : { ...current, study_id, owner, device_type };
    });
  }, [options, optionsPath]);

  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);
  const toggle = (id: number) => setSelected(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);
  const [form, setForm] = useState({ code: "", template_id: "", assay_id: "", group_id: me.group_id ? String(me.group_id) : "" });
  const [manualCode, setManualCode] = useState(false);
  const privileged = usePrivileged();
  const previewPath = creating && form.template_id && form.assay_id
    ? `/studies/next-code?template_id=${form.template_id}&assay_id=${form.assay_id}`
    : null;
  const preview = useFetch<{ code: string }>(previewPath);
  const [formError, setFormError] = useState<string | null>(null);

  async function create(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    try {
      const body = {
        code: manualCode ? form.code : "",
        template_id: Number(form.template_id),
        assay_id: form.assay_id ? Number(form.assay_id) : null,
        group_id: form.group_id ? Number(form.group_id) : null,
      };
      const created = await send<{ id: number }>("POST", "/studies", body);
      nav(`/studies/${created.id}`);
    } catch (err) {
      setFormError((err as Error).message);
    }
  }

  const select = (key: keyof Filters, choices: { value: string | number; label: string }[], disabled = false) => (
    <select value={filters[key]} disabled={disabled} onChange={(e) => set({ [key]: e.target.value })}>
      <option value="">{t("studies.any")}</option>
      {choices.map((o) => (
        <option key={o.value} value={o.value}>{o.label}</option>
      ))}
    </select>
  );

  return (
    <>
      <h1>{t("studies.title")}</h1>

      <div className="kpis">
        {([
          ["kpi.studies", kpis?.studies],
          ["kpi.ready", kpis?.ready_to_start],
          ["kpi.running", kpis?.running],
          ["kpi.archived", kpis?.archived],
        ] as const).map(([key, value]) => (
          <div key={key} className="kpi">
            <div className="value">{value ?? "–"}</div>
            <div className="label">{t(key)}</div>
          </div>
        ))}
      </div>

      <div className="card form filters">
        <StudyFilterPicker studies={options?.studies ?? []} value={filters.study_id} disabled={!options}
          onChange={(study_id) => set({ study_id })} />
        <label>
          {t("common.status")}
          {select("status", STATUSES.map((s) => ({ value: s, label: tr(`status.${s}`) })))}
        </label>
        <label>
          {t("studies.group")}
          {select("group_id", (groups.data ?? []).map((g) => ({ value: g.id, label: g.code })))}
        </label>
        <label>
          {t("filter.owner")}
          {select("owner", (options?.owners ?? []).map((owner) => ({ value: owner, label: owner })), !options)}
        </label>
        <label>
          {t("studies.template")}
          {select("template_id", (templates.data ?? []).map((x) => ({ value: x.id, label: x.name })))}
        </label>
        <label>
          {t("studies.assay")}
          {select("assay_id", (assays.data ?? []).map((a) => ({ value: a.id, label: a.code })))}
        </label>
        <label>
          {t("filter.device")}
          {select("device_type", (options?.device_types ?? []).map((device) => ({ value: device, label: device })), !options)}
        </label>
        <label>
          {t("filter.startCondition")}
          {select("start_condition", [
            { value: "full", label: t("start.full") },
            { value: "per_run", label: t("start.per_run") },
          ])}
        </label>
        <label>
          {t("filter.materialStatus")}
          {select("material_status", ["none", "ordered", "partial", "complete"].map((m) => ({ value: m, label: tr(`materialStatus.${m}`) })))}
        </label>
        <label className="check">
          <input type="checkbox" checked={filters.ready === "true"} onChange={(e) => set({ ready: e.target.checked ? "true" : "" })} />
          {t("filter.ready")}
        </label>
        <label>
          {t("filter.startFrom")}
          <input type="date" value={filters.start_from} onChange={(e) => set({ start_from: e.target.value })} />
        </label>
        <label>
          {t("filter.startTo")}
          <input type="date" value={filters.start_to} onChange={(e) => set({ start_to: e.target.value })} />
        </label>
        <label>
          {t("filter.archive")}
          <select value={filters.archive} disabled={Boolean(filters.status)} onChange={(e) => set({ archive: e.target.value })}>
            {["active", "archived", "all"].map((a) => (
              <option key={a} value={a}>{tr(`archive.${a}`)}</option>
            ))}
          </select>
        </label>
        {filterOptions.error && (
          <p role="alert" className="error wide">{t("filter.optionsUnavailable")}{" "}
            <button type="button" onClick={filterOptions.reload}>{t("filter.retryOptions")}</button>
          </p>
        )}
        <div className="actions">
          <button onClick={() => setFilters(NO_FILTER)}>{t("filter.reset")}</button>
          {canCreate && <button onClick={() => setCreating(!creating)}>{t("studies.new")}</button>}
          <button disabled={selected.length === 0} onClick={() => nav(`/orders/new?studies=${selected.join(",")}`)}>
            {t("orders.orderStudies")} ({selected.length})
          </button>
        </div>
      </div>

      {creating && (
        <form className="card form" onSubmit={create}>
          <label>
            {t("studies.code")}
            {manualCode ? (
              <input required value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} />
            ) : (
              <input disabled value={previewPath && !preview.error ? (preview.data?.code ?? "") : ""} placeholder={t("studies.codeAuto")} />
            )}
          </label>
          {privileged && (
            <label className="check">
              <input type="checkbox" checked={manualCode} onChange={(e) => setManualCode(e.target.checked)} />
              {t("studies.codeManual")}
            </label>
          )}
          <label>
            {t("studies.template")}
            <select required value={form.template_id} onChange={(e) => setForm({ ...form, template_id: e.target.value })}>
              <option value="">{t("studies.choose")}</option>
              {templates.data?.map((x) => (
                <option key={x.id} value={x.id}>{x.name}{x.id_prefix ? ` (${x.id_prefix})` : ""}</option>
              ))}
            </select>
          </label>
          <label>
            {t("studies.assay")}
            <select required={!manualCode} value={form.assay_id} onChange={(e) => setForm({ ...form, assay_id: e.target.value })}>
              <option value="">{t("studies.choose")}</option>
              {assays.data?.map((x) => (
                <option key={x.id} value={x.id}>{x.code}</option>
              ))}
            </select>
          </label>
          <label>
            {t("studies.group")}
            <select value={form.group_id} onChange={(e) => setForm({ ...form, group_id: e.target.value })}>
              <option value="">{t("studies.choose")}</option>
              {groups.data?.map((x) => (
                <option key={x.id} value={x.id}>{x.code}</option>
              ))}
            </select>
          </label>
          {!manualCode && previewPath && preview.error && <p className="error">{preview.error}</p>}
          {formError && <p className="error">{formError}</p>}
          <div className="actions">
            <button type="submit">{t("studies.create")}</button>
            <button type="button" onClick={() => setCreating(false)}>{t("common.cancel")}</button>
          </div>
        </form>
      )}

      {list.error && <p className="error">{list.error}</p>}
      {!data && !list.error && <p>{t("common.loading")}</p>}
      {data && (
        <table>
          <thead>
            <tr>
              <th />
              <th>{t("studies.code")}</th>
              <th>{t("studies.template")}</th>
              <th>{t("studies.assay")}</th>
              <th>{t("studies.group")}</th>
              <th>{t("studies.owner")}</th>
              <th>{t("common.status")}</th>
              <th>{t("filter.startCondition")}</th>
              <th>{t("filter.materialStatus")}</th>
              <th>{t("studies.plannedStart")}</th>
              <th className="num">{t("studies.runs")}</th>
              <th className="num">{t("studies.determinations")}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((s) => (
              <tr key={s.id} className={`clickable${s.status === "done" ? " muted" : ""}`} onClick={() => nav(`/studies/${s.id}`)}>
                <td onClick={(e) => e.stopPropagation()}>
                  <input type="checkbox" checked={selected.includes(s.id)} onChange={() => toggle(s.id)} />
                </td>
                <td>{s.code}</td>
                <td>{s.template_name}</td>
                <td>{s.assay_code}</td>
                <td>{s.group_code}</td>
                <td>{s.owner}</td>
                <td>{tr(`status.${s.status}`)}</td>
                <td>{tr(`start.${s.start_condition}`)}</td>
                <td>{tr(`materialStatus.${s.material_status}`)}{s.start_ready && s.status !== "running" && s.status !== "done" ? " ✓" : ""}</td>
                <td>{s.planned_start}</td>
                <td className="num">{s.runs}</td>
                <td className="num">{s.determinations}</td>
              </tr>
            ))}
            {data.length === 0 && (
              <tr>
                <td colSpan={12}>{t("common.none")}</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
    </>
  );
}
