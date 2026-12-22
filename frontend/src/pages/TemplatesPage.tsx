import { useMemo, useState } from "react";
import { api, send, type ParamEffect, type ParamType, type Template, type TemplateParam } from "../api";
import { useCan } from "../auth";
import RunEditor from "../components/RunEditor";
import { useI18n } from "../i18n";
import { prepareRunGroups, RUN_NUMBER_FIELDS } from "../runGroups";
import { useFetch } from "../useFetch";

const TYPES: ParamType[] = ["int", "decimal", "text", "bool", "choice", "date"];
const EFFECTS: ParamEffect[] = ["none", "general_buffer_pct", "sample_diluent_ul", "rounding_level", "round_to"];

// Spiegelt die Backend-Prüfung (api/templates.py): Datentyp und erlaubte Auswahlwerte je Rechenwirkung
const EFFECT_SPECS: Partial<Record<ParamEffect, { datatype: ParamType; choices?: string[] }>> = {
  general_buffer_pct: { datatype: "decimal" },
  sample_diluent_ul: { datatype: "decimal" },
  rounding_level: {
    datatype: "choice",
    choices: ["study", "lot", "timepoint", "condition", "timepoint_condition", "run", "block", "instrument", "device_type"],
  },
  round_to: { datatype: "choice", choices: ["package", "material_unit", "consumption_unit"] },
};

/** Hält Auswahlwerte und Standardwert nach einer Typ- oder Wirkungsänderung konsistent. */
function normalize(p: TemplateParam): TemplateParam {
  const choices = p.datatype === "choice" ? p.choices : null;
  const default_value = p.datatype === "choice" && p.default_value !== null && !choices?.includes(p.default_value) ? null : p.default_value;
  return { ...p, choices, default_value };
}

function withEffect(p: TemplateParam, effect: ParamEffect): TemplateParam {
  const spec = EFFECT_SPECS[effect];
  if (!spec) return { ...p, effect };
  let choices = p.choices;
  if (spec.choices) {
    const kept = spec.choices.filter((c) => p.choices?.includes(c));
    choices = kept.length ? kept : [...spec.choices];
  }
  return normalize({ ...p, effect, datatype: spec.datatype, choices });
}

type Draft = Omit<Template, "id" | "version"> & {
  id?: number;
};

const EMPTY: Draft = {
  name: "", id_prefix: "", run_defaults: { calib_points: 12, calib_replicates: 2, cc_replicates: 2 },
  run_plan: [], description: "", start_condition: "full", active: true, parameters: [],
};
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

  // Alle bisher verwendeten Parameter je Schlüssel, auch aus inaktiven Vorlagen
  const catalog = useMemo(() => {
    const map = new Map<string, TemplateParam[]>();
    for (const tpl of data ?? []) for (const p of tpl.parameters) map.set(p.key, [...(map.get(p.key) ?? []), p]);
    return map;
  }, [data]);

  const setParam = (i: number, patch: Partial<TemplateParam>) =>
    setDraft({ ...draft!, parameters: draft!.parameters.map((p, j) => (j === i ? normalize({ ...p, ...patch }) : p)) });

  const replaceParam = (i: number, next: TemplateParam) =>
    setDraft({ ...draft!, parameters: draft!.parameters.map((p, j) => (j === i ? next : p)) });

  function changeKey(i: number, key: string) {
    const current = draft!.parameters[i];
    const known = catalog.get(key);
    // Bekannten Schlüssel nur in eine noch leere Zeile übernehmen, damit Eingaben nicht überschrieben werden
    if (known && !current.label) {
      const src = known[known.length - 1];
      replaceParam(i, { ...src, choices: src.choices ? [...src.choices] : null });
    } else setParam(i, { key });
  }

  function conflicts(p: TemplateParam): string[] {
    const seen = new Set<string>();
    for (const o of catalog.get(p.key) ?? []) {
      if (o.datatype !== p.datatype || o.effect !== p.effect) seen.add(`${o.datatype} / ${tr(`effect.${o.effect}`)}`);
    }
    return [...seen];
  }

  const choiceLabel = (p: TemplateParam, c: string) => (EFFECT_SPECS[p.effect]?.choices ? tr(`choice.${c}`) : c);

  async function suggestPrefix() {
    try {
      const r = await api<{ id_prefix: string }>(`/templates/suggest-prefix?name=${encodeURIComponent(draft!.name)}`);
      setDraft({ ...draft!, id_prefix: r.id_prefix });
    } catch (e) {
      setFormError((e as Error).message);
    }
  }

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
            <label title={t("templates.idPrefixHint")}>
              {t("templates.idPrefix")}
              <span>
                <input
                  disabled={readOnly} style={{ width: "8rem" }} maxLength={12} value={draft.id_prefix}
                  onChange={(e) => setDraft({ ...draft, id_prefix: e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "") })}
                />{" "}
                {!readOnly && (
                  <button type="button" disabled={!draft.name} onClick={suggestPrefix}>{t("templates.suggest")}</button>
                )}
              </span>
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

          <h2>{t("templates.runDefaults")}</h2>
          <p className="muted">{t("templates.runDefaultsHint")}</p>
          <div className="form filters">
            {RUN_NUMBER_FIELDS.map((f) => (
              <label key={f} title={tr(`runHelp.${f}`)}>
                {tr(`run.${f}`)}
                <input
                  type="number" min={0} step={1} disabled={readOnly} className="narrow" value={draft.run_defaults[f] ?? ""}
                  onChange={(e) => {
                    const next = { ...draft.run_defaults };
                    if (e.target.value === "") delete next[f];
                    else next[f] = Number(e.target.value);
                    setDraft({ ...draft, run_defaults: next });
                  }}
                />
              </label>
            ))}
          </div>

          <h2>{t("templates.runPlan")}</h2>
          <p className="muted">{t("templates.runPlanHint")}</p>
          <RunEditor
            key={draft.id ?? "new"}
            runs={draft.run_plan} defaults={draft.run_defaults} readOnly={readOnly}
            onChange={(run_plan) => setDraft({ ...draft, run_plan })}
          />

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
                {draft.parameters.map((p, i) => {
                  const spec = EFFECT_SPECS[p.effect];
                  const otherKeys = new Set(draft.parameters.filter((_, j) => j !== i).map((x) => x.key));
                  const conflict = p.key ? conflicts(p) : [];
                  return (
                  <tr key={i}>
                    <td>
                      <input
                        disabled={readOnly} value={p.key} list={`param-keys-${i}`} placeholder={t("param.keyPick")}
                        onChange={(e) => changeKey(i, e.target.value)}
                      />
                      <datalist id={`param-keys-${i}`}>
                        {[...catalog.entries()].filter(([k]) => !otherKeys.has(k)).sort(([a], [b]) => a.localeCompare(b)).map(([k, ps]) => (
                          <option key={k} value={k}>{ps[ps.length - 1].label}</option>
                        ))}
                      </datalist>
                      {conflict.length > 0 && <small className="warn">{t("param.keyConflict")} {conflict.join("; ")}</small>}
                    </td>
                    <td><input disabled={readOnly} value={p.label} onChange={(e) => setParam(i, { label: e.target.value })} /></td>
                    <td>
                      <select
                        disabled={readOnly || !!spec} title={spec ? t("param.typeByEffect") : undefined}
                        value={p.datatype} onChange={(e) => setParam(i, { datatype: e.target.value as ParamType })}
                      >
                        {TYPES.map((x) => <option key={x} value={x}>{x}</option>)}
                      </select>
                    </td>
                    <td><input disabled={readOnly} className="narrow" value={p.unit} onChange={(e) => setParam(i, { unit: e.target.value })} /></td>
                    <td>
                      {p.datatype === "choice" ? (
                        <select
                          disabled={readOnly} value={p.default_value ?? ""}
                          onChange={(e) => setParam(i, { default_value: e.target.value || null })}
                        >
                          <option value="">–</option>
                          {(p.choices ?? []).map((c) => <option key={c} value={c}>{choiceLabel(p, c)}</option>)}
                        </select>
                      ) : (
                        <input
                          disabled={readOnly}
                          value={p.default_value ?? ""}
                          onChange={(e) => setParam(i, { default_value: e.target.value === "" ? null : e.target.value })}
                        />
                      )}
                    </td>
                    <td>
                      {p.datatype !== "choice" ? (
                        <span className="muted">–</span>
                      ) : spec?.choices ? (
                        <FixedChoices
                          options={spec.choices} selected={p.choices ?? []} disabled={readOnly} label={(c) => tr(`choice.${c}`)}
                          onChange={(choices) => setParam(i, { choices: choices.length ? choices : null })}
                        />
                      ) : (
                        <FreeChoices
                          values={p.choices ?? []} disabled={readOnly}
                          onChange={(choices) => setParam(i, { choices: choices.length ? choices : null })}
                        />
                      )}
                    </td>
                    <td>
                      <select disabled={readOnly} value={p.effect} onChange={(e) => replaceParam(i, withEffect(p, e.target.value as ParamEffect))}>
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
                  );
                })}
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
              <th>{t("templates.idPrefix")}</th>
              <th>{t("templates.startCondition")}</th>
              <th className="num">{t("templates.version")}</th>
              <th>{t("common.status")}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((x) => (
              <tr key={x.id} className={`clickable${x.active ? "" : " muted"}`}
                onClick={() => setDraft({ ...x, run_plan: prepareRunGroups(x.run_plan ?? []) })}
              >
                <td>{x.name}</td>
                <td>{x.id_prefix || <span className="warn">–</span>}</td>
                <td>{tr(`start.${x.start_condition}`)}</td>
                <td className="num">{x.version}</td>
                <td>{x.active ? t("common.active") : t("common.inactive")}</td>
              </tr>
            ))}
            {data.length === 0 && (
              <tr>
                <td colSpan={5}>{t("common.none")}</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
    </>
  );
}

function FixedChoices({ options, selected, disabled, label, onChange }: {
  options: string[]; selected: string[]; disabled: boolean; label: (c: string) => string; onChange: (v: string[]) => void;
}) {
  return (
    <div className="choices">
      {options.map((c) => (
        <label key={c} title={c}>
          <input
            type="checkbox" disabled={disabled} checked={selected.includes(c)}
            onChange={(e) => onChange(options.filter((o) => (o === c ? e.target.checked : selected.includes(o))))}
          />
          {label(c)}
        </label>
      ))}
    </div>
  );
}

function FreeChoices({ values, disabled, onChange }: { values: string[]; disabled: boolean; onChange: (v: string[]) => void }) {
  const { t } = useI18n();
  const [input, setInput] = useState("");
  const value = input.trim();
  const canAdd = !!value && !values.includes(value);
  const add = () => {
    if (!canAdd) return;
    onChange([...values, value]);
    setInput("");
  };
  const move = (i: number) => onChange(values.map((v, j) => (j === i - 1 ? values[i] : j === i ? values[i - 1] : v)));
  return (
    <div className="choices">
      {values.map((v, i) => (
        <span key={v} className="chip">
          {v}
          {!disabled && i > 0 && <button type="button" title={t("param.moveChoice")} onClick={() => move(i)}>‹</button>}
          {!disabled && <button type="button" title={t("param.removeChoice")} onClick={() => onChange(values.filter((x) => x !== v))}>×</button>}
        </span>
      ))}
      {!disabled && (
        <span>
          <input
            className="narrow" value={input} placeholder={t("param.newChoice")}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }}
          />{" "}
          <button type="button" disabled={!canAdd} onClick={add}>{t("param.addChoice")}</button>
        </span>
      )}
    </div>
  );
}
