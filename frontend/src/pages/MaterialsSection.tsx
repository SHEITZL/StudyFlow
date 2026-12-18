import { useState } from "react";
import type { Article, Material, MaterialProposal } from "../api";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";
import TestChangePanel from "./TestChangePanel";

const ROLES = [
  "well", "calibrator_well", "calibrator", "curve_control", "conjugate", "development", "stop_solution",
  "positive_control", "negative_control", "washing_concentrate", "washing_additive", "sample_diluent", "other",
];
const SCOPES = ["study", "lot", "timepoint", "condition", "timepoint_condition", "run", "block", "instrument", "device_type"];
const WHOLE_UNIT_MODES = ["none", "fresh", "additional"];
const WHOLE_UNIT_TYPES = ["Kit", "Kit / Packung", "Well-Träger", "Flasche", "Kartusche", "Stück"];
const DEAD_UNITS = ["", "µl", "mL", "Bestimmung"];

interface Props {
  studyId: number;
  assayId: number | null;
  // Gespeicherter Test und Codes für den Hinweis nach einem Testwechsel
  savedAssayId: number | null;
  assayCodes: Record<number, string>;
  foreignMaterials: boolean;
  materials: Material[];
  deviceTypes: string[];
  planLots: string[];
  readOnly: boolean;
  onChange: (m: Material[]) => void;
}

export const blankMaterial = (article_id: number, role: string, device_type: string, extra: Partial<Material> = {}): Material => ({
  article_id,
  role,
  device_type,
  material_buffer_pct: 0,
  source: "",
  dead_volume_amount: null,
  dead_volume_unit: "",
  dead_volume_scope: "study",
  dead_volume_included: false,
  whole_unit_mode: "none",
  whole_unit_scope: "timepoint",
  whole_unit_type: "Flasche",
  whole_unit_count: 0,
  lot_binding: {},
  ...extra,
});
const blank = blankMaterial;

export default function MaterialsSection({
  studyId, assayId, savedAssayId, assayCodes, foreignMaterials, materials, deviceTypes, planLots, readOnly, onChange,
}: Props) {
  const { t, tr } = useI18n();
  const articles = useFetch<Article[]>("/articles?limit=2000");
  const proposals = useFetch<MaterialProposal[]>(
    readOnly || !assayId
      ? null
      : `/studies/${studyId}/material-proposal?assay_id=${assayId}&device_types=${encodeURIComponent(deviceTypes.join(","))}`,
  );
  const [switching, setSwitching] = useState(false);
  const [switchedTo, setSwitchedTo] = useState<number | null>(null);
  const testChanged = !readOnly && !!assayId && materials.length > 0 && switchedTo !== assayId
    && (assayId !== savedAssayId || foreignMaterials);
  const [articleNo, setArticleNo] = useState("");
  const [chosenSet, setChosenSet] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const set = (i: number, patch: Partial<Material>) => onChange(materials.map((m, j) => (j === i ? { ...m, ...patch } : m)));

  function addArticle() {
    const art = articles.data?.find((a) => a.article_no === articleNo.trim());
    if (!art) return setError(t("material.unknownArticle"));
    setError(null);
    onChange([...materials, { ...blank(art.id, "other", deviceTypes[0] ?? ""), article_no: art.article_no, article_name: art.name }]);
    setArticleNo("");
  }

  function applySet(device: string) {
    const code = chosenSet[device];
    const chosen = proposals.data?.find((p) => p.device_type === device)?.sets.find((s) => s.code === code);
    if (!chosen) return;
    const existing = new Set(materials.map((m) => `${m.article_id}|${m.device_type}`));
    const added = chosen.items
      .filter((i) => !existing.has(`${i.article_id}|${device}`))
      .map((i) => blank(i.article_id, i.role, device, { article_no: i.article_no, article_name: i.article_name }));
    onChange([...materials, ...added]);
  }

  return (
    <section className="card">
      <h3>{t("material.title")}</h3>

      {testChanged && !switching && (
        <p className="warn">
          {assayId !== savedAssayId
            ? `${t("tc.banner")} (${savedAssayId ? assayCodes[savedAssayId] : "–"} → ${assayCodes[assayId!]}). ${t("tc.bannerText")}`
            : t("tc.bannerWarn")}{" "}
          <button onClick={() => setSwitching(true)}>{t("tc.open")}</button>
        </p>
      )}
      {switching && assayId && (
        <TestChangePanel
          studyId={studyId} assayId={assayId} assayCode={assayCodes[assayId] ?? ""}
          fromCode={savedAssayId && savedAssayId !== assayId ? assayCodes[savedAssayId] ?? "" : ""}
          materials={materials} runDevices={deviceTypes}
          onApply={(next) => { onChange(next); setSwitching(false); setSwitchedTo(assayId); }}
          onClose={() => setSwitching(false)}
        />
      )}

      {!readOnly && assayId && proposals.data && (
        <div className="toolbar">
          {proposals.data.every((p) => p.sets.length === 0) && <span className="muted">{t("material.noProposal")}</span>}
          {proposals.data
            .filter((p) => p.sets.length > 0)
            .map((p) => (
              <span key={p.device_type}>
                {t("material.proposal")} ({p.device_type}){" "}
                <select value={chosenSet[p.device_type] ?? ""} onChange={(e) => setChosenSet({ ...chosenSet, [p.device_type]: e.target.value })}>
                  <option value="" />
                  {p.sets.map((s) => (
                    <option key={s.code} value={s.code}>{s.code}</option>
                  ))}
                </select>{" "}
                <button disabled={!chosenSet[p.device_type]} onClick={() => applySet(p.device_type)}>{t("material.apply")}</button>
              </span>
            ))}
        </div>
      )}

      {materials.map((m, i) => (
        <div key={i} className="card material">
          <div className="form">
            <label className="wide">
              {t("material.article")}
              <input disabled value={`${m.article_no ?? m.article_id} – ${m.article_name ?? ""}`} />
            </label>
            <label>
              {t("material.role")}
              <select disabled={readOnly} value={m.role} onChange={(e) => set(i, { role: e.target.value })}>
                {ROLES.map((r) => <option key={r} value={r}>{tr(`reagent.${r}`)}</option>)}
              </select>
            </label>
            <label>
              {t("material.device")}
              <input disabled={readOnly} list="device-types" value={m.device_type} onChange={(e) => set(i, { device_type: e.target.value })} />
            </label>
            <label>
              {t("material.buffer")}
              <input type="number" min={0} step="any" disabled={readOnly} value={m.material_buffer_pct}
                onChange={(e) => set(i, { material_buffer_pct: Number(e.target.value) })} />
            </label>
            <label>
              {t("material.source")}
              <input disabled={readOnly} value={m.source} onChange={(e) => set(i, { source: e.target.value })} />
            </label>

            <label>
              {t("material.deadVolume")}
              <input type="number" min={0} step="any" disabled={readOnly} value={m.dead_volume_amount ?? ""}
                onChange={(e) => set(i, { dead_volume_amount: e.target.value === "" ? null : Number(e.target.value) })} />
            </label>
            <label>
              {t("material.deadUnit")}
              <select disabled={readOnly} value={m.dead_volume_unit} onChange={(e) => set(i, { dead_volume_unit: e.target.value })}>
                {DEAD_UNITS.map((u) => <option key={u} value={u}>{u}</option>)}
              </select>
            </label>
            <label>
              {t("material.deadScope")}
              <select disabled={readOnly} value={m.dead_volume_scope} onChange={(e) => set(i, { dead_volume_scope: e.target.value })}>
                {[...SCOPES, "opened_unit"].map((s) => <option key={s} value={s}>{tr(`choice.${s}`)}</option>)}
              </select>
            </label>
            <label className="check">
              <input type="checkbox" disabled={readOnly} checked={m.dead_volume_included}
                onChange={(e) => set(i, { dead_volume_included: e.target.checked })} />
              {t("material.deadIncluded")}
            </label>

            <label>
              {t("material.wholeMode")}
              <select disabled={readOnly} value={m.whole_unit_mode} onChange={(e) => set(i, { whole_unit_mode: e.target.value })}>
                {WHOLE_UNIT_MODES.map((x) => <option key={x} value={x}>{tr(`wu.${x}`)}</option>)}
              </select>
            </label>
            <label>
              {t("material.wholeScope")}
              <select disabled={readOnly || m.whole_unit_mode === "none"} value={m.whole_unit_scope}
                onChange={(e) => set(i, { whole_unit_scope: e.target.value })}>
                {SCOPES.map((s) => <option key={s} value={s}>{tr(`choice.${s}`)}</option>)}
              </select>
            </label>
            <label>
              {t("material.wholeType")}
              <select disabled={readOnly || m.whole_unit_mode === "none"} value={m.whole_unit_type}
                onChange={(e) => set(i, { whole_unit_type: e.target.value })}>
                {WHOLE_UNIT_TYPES.map((x) => <option key={x} value={x}>{x}</option>)}
              </select>
            </label>
            <label>
              {t("material.wholeCount")}
              <input type="number" min={0} step={1} disabled={readOnly || m.whole_unit_mode === "none"} value={m.whole_unit_count}
                onChange={(e) => set(i, { whole_unit_count: Number(e.target.value) })} />
            </label>
            {planLots.map((lot) => (
              <label key={lot}>
                {t("material.lotBinding")}: {lot}
                <input
                  disabled={readOnly}
                  value={m.lot_binding?.[lot] ?? ""}
                  onChange={(e) => {
                    const next = { ...(m.lot_binding ?? {}) };
                    if (e.target.value) next[lot] = e.target.value;
                    else delete next[lot];
                    set(i, { lot_binding: next });
                  }}
                />
              </label>
            ))}
          </div>
          {!readOnly && <button onClick={() => onChange(materials.filter((_, j) => j !== i))}>{t("common.remove")}</button>}
        </div>
      ))}
      <datalist id="device-types">
        {deviceTypes.map((d) => <option key={d} value={d} />)}
      </datalist>

      {!readOnly && (
        <div className="toolbar">
          <input list="article-list" value={articleNo} placeholder={t("material.articlePlaceholder")} onChange={(e) => setArticleNo(e.target.value)} />
          <datalist id="article-list">
            {articles.data?.map((a) => <option key={a.id} value={a.article_no}>{a.name}</option>)}
          </datalist>
          <button onClick={addArticle}>{t("material.add")}</button>
          {error && <span className="error">{error}</span>}
        </div>
      )}
    </section>
  );
}
