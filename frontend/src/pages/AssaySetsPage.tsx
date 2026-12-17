import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { send, type Article, type Assay, type AssaySet, type RoleChange, type SetImpact } from "../api";
import { useCan } from "../auth";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

const ROLES = [
  "well", "calibrator_well", "calibrator", "curve_control", "conjugate", "development", "stop_solution",
  "positive_control", "negative_control", "washing_concentrate", "washing_additive", "sample_diluent", "other",
];

const NO_FILTER = { q: "", assay_id: "", device_type: "", role: "", status: "active" };

interface Draft {
  id?: number;
  code: string;
  assay_id: string;
  device_type: string;
  active: boolean;
  items: { role: string; article_id: number | null; label: string }[];
}

const articleLabel = (a: { article_no: string; name: string }) => `${a.article_no} – ${a.name}`;

export default function AssaySetsPage() {
  const { t, tr } = useI18n();
  const canEdit = useCan("RM-17");
  const sets = useFetch<AssaySet[]>("/assay-sets");
  const assays = useFetch<Assay[]>("/assays");
  const articles = useFetch<Article[]>(canEdit ? "/articles?limit=2000" : null);
  const [filters, setFilters] = useState(NO_FILTER);
  const [open, setOpen] = useState<number | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [impact, setImpact] = useState<{ set: AssaySet; studies: SetImpact[] } | null>(null);

  const devices = useMemo(() => [...new Set((sets.data ?? []).map((s) => s.device_type).filter(Boolean))].sort(), [sets.data]);

  const shown = useMemo(() => {
    const q = filters.q.trim().toLowerCase();
    return (sets.data ?? []).filter((s) => {
      if (filters.status !== "all" && s.active !== (filters.status === "active")) return false;
      if (filters.assay_id && String(s.assay_id) !== filters.assay_id) return false;
      if (filters.device_type && s.device_type !== filters.device_type) return false;
      if (filters.role && !s.items.some((i) => i.role === filters.role)) return false;
      if (!q) return true;
      const text = [s.code, s.assay_code, ...s.items.flatMap((i) => [i.article_no, i.article_name])].join(" ").toLowerCase();
      return text.includes(q);
    });
  }, [sets.data, filters]);

  const q = filters.q.trim().toLowerCase();
  const hit = (i: { article_no: string; article_name: string }) =>
    !!q && (i.article_no.toLowerCase().includes(q) || i.article_name.toLowerCase().includes(q));

  const edit = (s: AssaySet, copy = false) =>
    setDraft({
      id: copy ? undefined : s.id,
      code: copy ? "" : s.code,
      assay_id: String(s.assay_id),
      device_type: s.device_type,
      active: s.active,
      items: s.items.map((i) => ({ role: i.role, article_id: i.article_id, label: articleLabel({ article_no: i.article_no, name: i.article_name }) })),
    });

  async function saved(set: AssaySet) {
    setDraft(null);
    sets.reload();
    setOpen(set.id);
    if (set.changes.length) {
      const studies = await send<SetImpact[]>("POST", `/assay-sets/${set.id}/impact`, { changes: set.changes });
      setImpact({ set, studies });
    } else setImpact(null);
  }

  const setFilter = (patch: Partial<typeof NO_FILTER>) => setFilters({ ...filters, ...patch });

  return (
    <>
      <h1>{t("sets.title")}</h1>

      <div className="card form filters">
        <label>
          {t("common.search")}
          <input value={filters.q} placeholder={t("sets.search")} onChange={(e) => setFilter({ q: e.target.value })} />
        </label>
        <label>
          {t("sets.assay")}
          <select value={filters.assay_id} onChange={(e) => setFilter({ assay_id: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {assays.data?.map((a) => <option key={a.id} value={a.id}>{a.code}</option>)}
          </select>
        </label>
        <label>
          {t("sets.device")}
          <select value={filters.device_type} onChange={(e) => setFilter({ device_type: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {devices.map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        </label>
        <label>
          {t("sets.role")}
          <select value={filters.role} onChange={(e) => setFilter({ role: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {ROLES.map((r) => <option key={r} value={r}>{tr(`reagent.${r}`)}</option>)}
          </select>
        </label>
        <label>
          {t("common.status")}
          <select value={filters.status} onChange={(e) => setFilter({ status: e.target.value })}>
            <option value="active">{t("common.active")}</option>
            <option value="inactive">{t("common.inactive")}</option>
            <option value="all">{t("studies.any")}</option>
          </select>
        </label>
        <div className="actions">
          <button onClick={() => setFilters(NO_FILTER)}>{t("filter.reset")}</button>
          {canEdit && (
            <button onClick={() => setDraft({ code: "", assay_id: "", device_type: "", active: true, items: [] })}>{t("common.new")}</button>
          )}
          <span className="muted" style={{ alignSelf: "center" }}>{shown.length} {t("sets.hits")}</span>
        </div>
      </div>

      {draft && (
        <SetEditor
          draft={draft} assays={assays.data ?? []} articles={articles.data ?? []} devices={devices}
          onCancel={() => setDraft(null)} onSaved={saved}
        />
      )}

      {impact && <ImpactPanel set={impact.set} studies={impact.studies} onClose={() => setImpact(null)} />}

      {sets.error && <p className="error">{sets.error}</p>}
      {!sets.data && !sets.error && <p>{t("common.loading")}</p>}
      {sets.data && (
        <table>
          <thead>
            <tr>
              <th>{t("sets.code")}</th>
              <th>{t("sets.assay")}</th>
              <th>{t("sets.device")}</th>
              <th className="num">{t("sets.count")}</th>
              <th className="num">{t("sets.version")}</th>
              <th>{t("common.status")}</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((s) => (
              <Fragment key={s.id}>
                <tr className={`clickable${s.active ? "" : " muted"}`} onClick={() => setOpen(open === s.id ? null : s.id)}>
                  <td>{s.code}</td>
                  <td>{s.assay_code}</td>
                  <td>{s.device_type}</td>
                  <td className="num">{s.items.length}</td>
                  <td className="num">{s.version}</td>
                  <td>{s.active ? t("common.active") : t("common.inactive")}</td>
                </tr>
                {open === s.id && (
                  <tr>
                    <td colSpan={6}>
                      <ul className="items">
                        {s.items.map((i) => (
                          <li key={i.role}>
                            {tr(`reagent.${i.role}`)}: {hit(i) ? <mark>{articleLabel({ article_no: i.article_no, name: i.article_name })}</mark> : articleLabel({ article_no: i.article_no, name: i.article_name })}
                          </li>
                        ))}
                      </ul>
                      {canEdit && (
                        <p className="actions">
                          <button onClick={() => edit(s)}>{t("common.edit")}</button>
                          <button onClick={() => edit(s, true)}>{t("sets.copy")}</button>
                        </p>
                      )}
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
            {shown.length === 0 && (
              <tr>
                <td colSpan={6}>{t("common.none")}</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
    </>
  );
}

function SetEditor({ draft: initial, assays, articles, devices, onCancel, onSaved }: {
  draft: Draft; assays: Assay[]; articles: Article[]; devices: string[];
  onCancel: () => void; onSaved: (s: AssaySet) => void;
}) {
  const { t, tr } = useI18n();
  const [d, setD] = useState(initial);
  const [reason, setReason] = useState("");
  const [copyRules, setCopyRules] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const isNew = d.id === undefined;
  const byLabel = useMemo(() => new Map(articles.map((a) => [articleLabel(a), a.id])), [articles]);
  const used = new Set(d.items.map((i) => i.role));

  const setItem = (i: number, patch: Partial<Draft["items"][number]>) =>
    setD({ ...d, items: d.items.map((x, j) => (j === i ? { ...x, ...patch } : x)) });

  const pick = (i: number, text: string) => setItem(i, { label: text, article_id: byLabel.get(text) ?? null });

  async function save() {
    setError(null);
    if (d.items.some((i) => i.article_id === null)) {
      setError(t("sets.unknownArticle"));
      return;
    }
    const items = d.items.map((i) => ({ role: i.role, article_id: i.article_id }));
    try {
      const result = isNew
        ? await send<AssaySet>("POST", "/assay-sets", {
            code: d.code, assay_id: Number(d.assay_id), device_type: d.device_type, active: d.active, items,
          })
        : await send<AssaySet>("PATCH", `/assay-sets/${d.id}`, { active: d.active, items, reason, copy_rules: copyRules });
      onSaved(result);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section className="card">
      <div className="form">
        <label>
          {t("sets.code")}
          <input disabled={!isNew} value={d.code} onChange={(e) => setD({ ...d, code: e.target.value })} />
        </label>
        <label>
          {t("sets.assay")}
          <select disabled={!isNew} value={d.assay_id} onChange={(e) => setD({ ...d, assay_id: e.target.value })}>
            <option value="">{t("studies.choose")}</option>
            {assays.map((a) => <option key={a.id} value={a.id}>{a.code}</option>)}
          </select>
        </label>
        <label>
          {t("sets.device")}
          <input disabled={!isNew} list="set-devices" value={d.device_type} onChange={(e) => setD({ ...d, device_type: e.target.value })} />
          <datalist id="set-devices">{devices.map((x) => <option key={x} value={x} />)}</datalist>
        </label>
        <label className="check">
          <input type="checkbox" checked={d.active} onChange={(e) => setD({ ...d, active: e.target.checked })} />
          {t("common.active")}
        </label>
      </div>

      <table>
        <thead>
          <tr>
            <th>{t("common.role")}</th>
            <th>{t("sets.article")}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {d.items.map((item, i) => (
            <tr key={i}>
              <td>
                <select value={item.role} onChange={(e) => setItem(i, { role: e.target.value })}>
                  {ROLES.filter((r) => r === item.role || !used.has(r)).map((r) => <option key={r} value={r}>{tr(`reagent.${r}`)}</option>)}
                </select>
              </td>
              <td>
                <input
                  className="wideinput" list="set-articles" placeholder={t("sets.articlePick")} value={item.label}
                  onChange={(e) => pick(i, e.target.value)}
                />
                {item.article_id === null && item.label && <small className="error"> {t("sets.unknownArticle")}</small>}
              </td>
              <td>
                <button onClick={() => setD({ ...d, items: d.items.filter((_, j) => j !== i) })}>
                  {t("common.remove")}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <datalist id="set-articles">{articles.map((a) => <option key={a.id} value={articleLabel(a)} />)}</datalist>
      <p>
        <button
          disabled={used.size === ROLES.length}
          onClick={() => setD({ ...d, items: [...d.items, { role: ROLES.find((r) => !used.has(r))!, article_id: null, label: "" }] })}
        >
          {t("sets.addItem")}
        </button>
      </p>

      {!isNew && (
        <div className="form">
          <label className="wide">
            {t("sets.reason")}
            <input value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <label className="check wide">
            <input type="checkbox" checked={copyRules} onChange={(e) => setCopyRules(e.target.checked)} />
            {t("sets.copyRules")}
          </label>
        </div>
      )}
      {error && <p className="error">{error}</p>}
      <div className="actions">
        <button disabled={!isNew && !reason.trim()} onClick={save}>{t("common.save")}</button>
        <button onClick={onCancel}>{t("common.cancel")}</button>
      </div>
    </section>
  );
}

function ImpactPanel({ set, studies, onClose }: { set: AssaySet; studies: SetImpact[]; onClose: () => void }) {
  const { t, tr } = useI18n();
  const [selected, setSelected] = useState<number[]>([]);
  const [reason, setReason] = useState("");
  const [result, setResult] = useState<{ updated: string[]; notify_owners: string[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const toggle = (id: number) => setSelected(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);

  async function apply() {
    setError(null);
    try {
      const changes: RoleChange[] = set.changes;
      setResult(await send("POST", `/assay-sets/${set.id}/propagate`, { changes, study_ids: selected, reason }));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const conflictText = (c: SetImpact["conflicts"]) =>
    [
      c.open_order_lines ? `${c.open_order_lines} ${t("sets.openOrders")}` : "",
      c.assigned_units ? `${c.assigned_units} ${t("sets.assigned")}` : "",
      c.consumed_units ? `${c.consumed_units} ${t("sets.consumed")}` : "",
    ].filter(Boolean).join(", ");

  return (
    <section className="card">
      <h2>{t("sets.impactTitle")}: {set.code} (v{set.version})</h2>
      <p className="muted">{t("sets.impactHint")}</p>
      {result ? (
        <>
          <p>{t("sets.applied")}: {result.updated.join(", ")}</p>
          {result.notify_owners.length > 0 && <p className="warn">{t("sets.notify")}: {result.notify_owners.join(", ")}</p>}
        </>
      ) : studies.length === 0 ? (
        <p>{t("sets.impactNone")}</p>
      ) : (
        <>
          <table>
            <thead>
              <tr>
                <th />
                <th>{t("studies.code")}</th>
                <th>{t("common.status")}</th>
                <th>{t("filter.owner")}</th>
                <th>{t("sets.roles")}</th>
                <th>{t("sets.conflicts")}</th>
              </tr>
            </thead>
            <tbody>
              {studies.map((s) => (
                <tr key={s.study_id}>
                  <td>
                    <input type="checkbox" disabled={!s.can_apply} checked={selected.includes(s.study_id)} onChange={() => toggle(s.study_id)} />
                  </td>
                  <td><Link to={`/studies/${s.study_id}`}>{s.code}</Link></td>
                  <td>{tr(`status.${s.status}`)}</td>
                  <td>{s.owner}</td>
                  <td>{s.roles.map((r) => tr(`reagent.${r}`)).join(", ")}</td>
                  <td className="warn">{s.can_apply ? conflictText(s.conflicts) : t("sets.noRight")}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="form">
            <label className="wide">
              {t("sets.applyReason")}
              <input value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
          </div>
        </>
      )}
      {error && <p className="error">{error}</p>}
      <div className="actions">
        {!result && studies.length > 0 && (
          <button disabled={!selected.length || !reason.trim()} onClick={apply}>{t("sets.apply")} ({selected.length})</button>
        )}
        <button onClick={onClose}>{t("sets.close")}</button>
      </div>
    </section>
  );
}
