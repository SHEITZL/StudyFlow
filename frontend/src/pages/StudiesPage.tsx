import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { send, type Assay, type Group, type StudySummary, type Template } from "../api";
import { useCan } from "../auth";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

const STATUSES = ["draft", "design_done", "ordered", "materials_available", "running", "done"] as const;

export default function StudiesPage() {
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const canCreate = useCan("RM-05");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [groupId, setGroupId] = useState("");
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (status) params.set("status", status);
  if (groupId) params.set("group_id", groupId);
  const { data, error } = useFetch<StudySummary[]>(`/studies?${params}`);
  const groups = useFetch<Group[]>("/groups");
  const templates = useFetch<Template[]>("/templates");
  const assays = useFetch<Assay[]>("/assays");

  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ code: "", template_id: "", assay_id: "", group_id: "" });
  const [formError, setFormError] = useState<string | null>(null);

  async function create(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    try {
      const body = {
        code: form.code,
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

  return (
    <>
      <h1>{t("studies.title")}</h1>
      <div className="toolbar">
        <input value={q} placeholder={t("studies.code")} onChange={(e) => setQ(e.target.value)} />
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t("studies.any")}</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>{tr(`status.${s}`)}</option>
          ))}
        </select>
        <select value={groupId} onChange={(e) => setGroupId(e.target.value)}>
          <option value="">{t("studies.any")}</option>
          {groups.data?.map((g) => (
            <option key={g.id} value={g.id}>{g.code}</option>
          ))}
        </select>
        {canCreate && <button onClick={() => setCreating(!creating)}>{t("studies.new")}</button>}
      </div>

      {creating && (
        <form className="card form" onSubmit={create}>
          <label>
            {t("studies.code")}
            <input required value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} />
          </label>
          <label>
            {t("studies.template")}
            <select required value={form.template_id} onChange={(e) => setForm({ ...form, template_id: e.target.value })}>
              <option value="">{t("studies.choose")}</option>
              {templates.data?.map((x) => (
                <option key={x.id} value={x.id}>{x.name}</option>
              ))}
            </select>
          </label>
          <label>
            {t("studies.assay")}
            <select value={form.assay_id} onChange={(e) => setForm({ ...form, assay_id: e.target.value })}>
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
          {formError && <p className="error">{formError}</p>}
          <div className="actions">
            <button type="submit">{t("studies.create")}</button>
            <button type="button" onClick={() => setCreating(false)}>{t("common.cancel")}</button>
          </div>
        </form>
      )}

      {error && <p className="error">{error}</p>}
      {!data && !error && <p>{t("common.loading")}</p>}
      {data && (
        <table>
          <thead>
            <tr>
              <th>{t("studies.code")}</th>
              <th>{t("studies.template")}</th>
              <th>{t("studies.assay")}</th>
              <th>{t("studies.group")}</th>
              <th>{t("studies.owner")}</th>
              <th>{t("common.status")}</th>
              <th>{t("studies.plannedStart")}</th>
              <th className="num">{t("studies.runs")}</th>
              <th className="num">{t("studies.determinations")}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((s) => (
              <tr key={s.id} className="clickable" onClick={() => nav(`/studies/${s.id}`)}>
                <td>{s.code}</td>
                <td>{s.template_name}</td>
                <td>{s.assay_code}</td>
                <td>{s.group_code}</td>
                <td>{s.owner}</td>
                <td>{tr(`status.${s.status}`)}</td>
                <td>{s.planned_start}</td>
                <td className="num">{s.runs}</td>
                <td className="num">{s.determinations}</td>
              </tr>
            ))}
            {data.length === 0 && (
              <tr>
                <td colSpan={9}>{t("common.none")}</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
    </>
  );
}
