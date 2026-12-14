import { useState } from "react";
import { send, type ParamEffect, type ParamType, type Template, type TemplateParam } from "../api";
import { useCan } from "../auth";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

const TYPES: ParamType[] = ["int", "decimal", "text", "bool", "choice", "date"];
const EFFECTS: ParamEffect[] = ["none", "general_buffer_pct", "sample_diluent_ul", "rounding_level", "round_to"];

interface Draft {
  id?: number;
  name: string;
  description: string;
  start_condition: "full" | "per_run";
  active: boolean;
  parameters: TemplateParam[];
}

const EMPTY: Draft = { name: "", description: "", start_condition: "full", active: true, parameters: [] };
const EMPTY_PARAM: TemplateParam = { key: "", label: "", datatype: "text", unit: "", default_value: null, choices: null, effect: "none" };

export default function TemplatesPage() {
  const { t, tr } = useI18n();
  const canCreate = useCan("RM-02");
  const canEdit = useCan("RM-03");
  const canDelete = useCan("RM-04");
  const { data, error, reload } = useFetch<Template[]>("/templates?include_inactive=true");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const readOnly = draft?.id ? !canEdit : !canCreate;

  const setParam = (i: number, patch: Partial<TemplateParam>) =>
    setDraft({ ...draft!, parameters: draft!.parameters.map((p, j) => (j === i ? { ...p, ...patch } : p)) });

  async function save() {
    if (!draft) return;
    setFormError(null);
    const { id, ...body } = draft;
    try {
      if (id) await send("PUT", `/templates/${id}`, body);
      else await send("POST", "/templates", body);
      setDraft(null);
      reload();
    } catch (e) {
      setFormError((e as Error).message);
    }
  }

  async function remove() {
    if (!draft?.id || !window.confirm(t("common.delete") + "?")) return;
    try {
      await send("DELETE", `/templates/${draft.id}`);
      setDraft(null);
      reload();
    } catch (e) {
      setFormError((e as Error).message);
    }
  }

  return (
    <>
      <h1>{t("templates.title")}</h1>
      {canCreate && (
        <p>
          <button onClick={() => setDraft({ ...EMPTY })}>{t("common.new")}</button>
        </p>
      )}
      {error && <p className="error">{error}</p>}

      {draft && (
        <section className="card">
          <div className="form">
            <label>
              {t("common.name")}
              <input disabled={readOnly} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
            </label>
            <label>
              {t("templates.startCondition")}
              <select
                disabled={readOnly}
                value={draft.start_condition}
                onChange={(e) => setDraft({ ...draft, start_condition: e.target.value as Draft["start_condition"] })}
              >
                <option value="full">{t("start.full")}</option>
                <option value="per_run">{t("start.per_run")}</option>
              </select>
            </label>
            <label className="check">
              <input type="checkbox" disabled={readOnly} checked={draft.active} onChange={(e) => setDraft({ ...draft, active: e.target.checked })} />
              {t("common.active")}
            </label>
            <label className="wide">
              {t("templates.description")}
              <textarea disabled={readOnly} value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
            </label>
          </div>

          <h2>{t("templates.params")}</h2>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>{t("param.key")}</th>
                  <th>{t("param.label")}</th>
                  <th>{t("param.datatype")}</th>
                  <th>{t("param.unit")}</th>
                  <th>{t("param.default")}</th>
                  <th>{t("param.choices")}</th>
                  <th>{t("param.effect")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {draft.parameters.map((p, i) => (
                  <tr key={i}>
                    <td><input disabled={readOnly} value={p.key} onChange={(e) => setParam(i, { key: e.target.value })} /></td>
                    <td><input disabled={readOnly} value={p.label} onChange={(e) => setParam(i, { label: e.target.value })} /></td>
                    <td>
                      <select disabled={readOnly} value={p.datatype} onChange={(e) => setParam(i, { datatype: e.target.value as ParamType })}>
                        {TYPES.map((x) => <option key={x} value={x}>{x}</option>)}
                      </select>
                    </td>
                    <td><input disabled={readOnly} className="narrow" value={p.unit} onChange={(e) => setParam(i, { unit: e.target.value })} /></td>
                    <td>
                      <input
                        disabled={readOnly}
                        value={p.default_value ?? ""}
                        onChange={(e) => setParam(i, { default_value: e.target.value === "" ? null : e.target.value })}
                      />
                    </td>
                    <td>
                      <input
                        disabled={readOnly || p.datatype !== "choice"}
                        value={p.choices?.join(",") ?? ""}
                        onChange={(e) => setParam(i, { choices: e.target.value ? e.target.value.split(",").map((c) => c.trim()) : null })}
                      />
                    </td>
                    <td>
                      <select disabled={readOnly} value={p.effect} onChange={(e) => setParam(i, { effect: e.target.value as ParamEffect })}>
                        {EFFECTS.map((x) => <option key={x} value={x}>{tr(`effect.${x}`)}</option>)}
                      </select>
                    </td>
                    <td>
                      {!readOnly && (
                        <button onClick={() => setDraft({ ...draft, parameters: draft.parameters.filter((_, j) => j !== i) })}>
                          {t("common.remove")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!readOnly && (
            <p>
              <button onClick={() => setDraft({ ...draft, parameters: [...draft.parameters, { ...EMPTY_PARAM }] })}>
                {t("templates.addParam")}
              </button>
            </p>
          )}
          {formError && <p className="error">{formError}</p>}
          <div className="actions">
            {!readOnly && <button onClick={save}>{t("common.save")}</button>}
            {draft.id && canDelete && <button className="danger" onClick={remove}>{t("common.delete")}</button>}
            <button onClick={() => setDraft(null)}>{t("common.cancel")}</button>
          </div>
        </section>
      )}

      {data && (
        <table>
          <thead>
            <tr>
              <th>{t("common.name")}</th>
              <th>{t("templates.startCondition")}</th>
              <th className="num">{t("templates.version")}</th>
              <th>{t("common.status")}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((x) => (
              <tr key={x.id} className={`clickable${x.active ? "" : " muted"}`} onClick={() => setDraft({ ...x })}>
                <td>{x.name}</td>
                <td>{tr(`start.${x.start_condition}`)}</td>
                <td className="num">{x.version}</td>
                <td>{x.active ? t("common.active") : t("common.inactive")}</td>
              </tr>
            ))}
            {data.length === 0 && (
              <tr>
                <td colSpan={4}>{t("common.none")}</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
    </>
  );
}
