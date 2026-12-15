import { Fragment, useState } from "react";
import { api, ApiError, send, type Article, type StockBatch, type StockBatchDetail, type StockKpis, type StudySummary } from "../api";
import { useCan } from "../auth";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

const NO_FILTER = { q: "", status: "all", expiry_within: "", location: "", category: "", unit: "", study_id: "", expiry_from: "", expiry_to: "" };
const fmt = (n: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 }).format(n);

export default function StockPage() {
  const { t, tr } = useI18n();
  const [filters, setFilters] = useState(NO_FILTER);
  const set = (p: Partial<typeof NO_FILTER>) => setFilters({ ...filters, ...p });
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([k, v]) => v && v !== "all" && params.set(k, v));
  if (filters.status !== "all") params.set("status", filters.status);
  const query = params.toString();
  const { data, error, reload } = useFetch<StockBatch[]>(`/stock/batches?${query}`);
  const kpis = useFetch<StockKpis>(`/stock/summary?${query}`);
  const articles = useFetch<Article[]>("/articles?limit=2000");
  const studies = useFetch<StudySummary[]>("/studies?archive=active");
  const distinct = (pick: (a: Article) => string) => [...new Set((articles.data ?? []).map(pick).filter(Boolean))].sort();
  const [open, setOpen] = useState<number | null>(null);

  return (
    <>
      <h1>{t("stock.title")}</h1>
      <div className="kpis">
        {([
          ["kpi.batches", kpis.data?.batches],
          ["kpi.freeUsable", kpis.data?.with_free_usable_stock],
          ["kpi.exp30", kpis.data?.expiring_30],
          ["kpi.exp90", kpis.data?.expiring_90],
          ["kpi.expired", kpis.data?.expired],
        ] as const).map(([key, value]) => (
          <div key={key} className="kpi">
            <div className="value">{value ?? "–"}</div>
            <div className="label">{t(key)}</div>
          </div>
        ))}
      </div>

      <div className="card form filters">
        <label>
          {t("stock.search")}
          <input value={filters.q} onChange={(e) => set({ q: e.target.value })} />
        </label>
        <label>
          {t("common.status")}
          <select value={filters.status} onChange={(e) => set({ status: e.target.value })}>
            {["all", "free", "usable", "assigned", "expired"].map((s) => (
              <option key={s} value={s}>{tr(`stock.status.${s}`)}</option>
            ))}
          </select>
        </label>
        <label>
          {t("stock.within")} ({t("stock.days")})
          <select value={filters.expiry_within} onChange={(e) => set({ expiry_within: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {[30, 60, 90].map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        </label>
        <label>
          {t("delivery.location")}
          <input value={filters.location} onChange={(e) => set({ location: e.target.value })} />
        </label>
        <label>
          {t("filter.category")}
          <select value={filters.category} onChange={(e) => set({ category: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {distinct((a) => a.category).map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label>
          {t("filter.unit")}
          <select value={filters.unit} onChange={(e) => set({ unit: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {distinct((a) => a.material_unit).map((u) => <option key={u} value={u}>{u}</option>)}
          </select>
        </label>
        <label>
          {t("stock.study")}
          <select value={filters.study_id} onChange={(e) => set({ study_id: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {(studies.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}
          </select>
        </label>
        <label>
          {t("filter.expiryFrom")}
          <input type="date" value={filters.expiry_from} onChange={(e) => set({ expiry_from: e.target.value })} />
        </label>
        <label>
          {t("filter.expiryTo")}
          <input type="date" value={filters.expiry_to} onChange={(e) => set({ expiry_to: e.target.value })} />
        </label>
        <div className="actions">
          <button onClick={() => setFilters(NO_FILTER)}>{t("filter.reset")}</button>
        </div>
      </div>

      {error && <p className="error">{error}</p>}
      {data && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>{t("material.article")}</th>
                <th>{t("stock.lot")}</th>
                <th>{t("stock.expiry")}</th>
                <th>{t("stock.bulk")}</th>
                <th className="num">{t("stock.physical")}</th>
                <th className="num">{t("stock.assigned")}</th>
                <th className="num">{t("stock.consumed")}</th>
                <th className="num">{t("stock.free")}</th>
                <th className="num">{t("stock.packages")}</th>
                <th>{t("stock.studies")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((b) => (
                <Fragment key={b.id}>
                  <tr className={`clickable${b.expired ? " overdue" : ""}`} onClick={() => setOpen(open === b.id ? null : b.id)}>
                    <td>{b.article_no} – {b.article_name}</td>
                    <td>{b.label}</td>
                    <td>
                      {b.expiry_date}
                      {b.expired ? <span className="error"> ({t("stock.expired")})</span> : b.days_to_expiry <= 30 ? <span className="warn"> ({b.days_to_expiry} {t("stock.days")})</span> : null}
                    </td>
                    <td>{b.bulk_manufacture_date}</td>
                    <td className="num">{fmt(b.physical)} {b.material_unit}</td>
                    <td className="num">{fmt(b.assigned)}</td>
                    <td className="num">{fmt(b.consumed)}</td>
                    <td className="num"><strong>{fmt(b.free)}</strong></td>
                    <td className="num">{fmt(b.physical_packages)} {b.package_unit}</td>
                    <td>{b.assignments.map((a) => a.study_code).filter((v, i, arr) => arr.indexOf(v) === i).join(", ")}</td>
                  </tr>
                  {open === b.id && (
                    <tr>
                      <td colSpan={10}><BatchDetail id={b.id} onChange={reload} /></td>
                    </tr>
                  )}
                </Fragment>
              ))}
              {data.length === 0 && (
                <tr>
                  <td colSpan={10}>{t("common.none")}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function BatchDetail({ id, onChange }: { id: number; onChange: () => void }) {
  const { t, tr } = useI18n();
  const canAssign = useCan("RM-38");
  const canRelease = useCan("RM-39");
  const canCorrect = useCan("RM-36");
  const { data, error, reload } = useFetch<StockBatchDetail>(`/stock/batches/${id}`);
  const studies = useFetch<StudySummary[]>("/studies?archive=active");
  const [form, setForm] = useState({ study_id: "", plan_lot: "Lot 1", device_type: "", units: "" });
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const [expiry, setExpiry] = useState("");
  const [bulk, setBulk] = useState("");

  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>{t("common.loading")}</p>;

  async function act(fn: () => Promise<{ notify_owners?: string[] } | void>) {
    setMsg(null);
    try {
      const res = await fn();
      if (res && res.notify_owners && res.notify_owners.length) setMsg({ text: `${t("stock.notify")} ${res.notify_owners.join(", ")}`, ok: true });
      reload();
      onChange();
    } catch (e) {
      let text = (e as Error).message;
      if (e instanceof ApiError) {
        try {
          const d = JSON.parse(e.detail);
          if (d.code) text = tr(`delivery.err.${d.code}`);
        } catch {
          /* kein JSON */
        }
      }
      setMsg({ text, ok: false });
    }
  }

  const body = () => ({
    batch_id: id, study_id: Number(form.study_id), plan_lot: form.plan_lot, device_type: form.device_type, units: Number(form.units),
  });
  const reason = () => (window.prompt(t("stock.reasonPrompt")) ?? "").trim();

  return (
    <div className="card">
      <p>
        {t("stock.locations")}: {data.locations.join(", ") || "–"} · {t("stock.freeUsable")}: <strong>{fmt(data.free_usable)}</strong> {data.material_unit}
      </p>

      {data.assignments.length > 0 && (
        <table>
          <tbody>
            {data.assignments.map((a, i) => (
              <tr key={i}>
                <td>{a.study_code}</td>
                <td>{a.plan_lot}</td>
                <td>{a.device_type}</td>
                <td className="num">{fmt(a.units)} {data.material_unit}</td>
                <td>
                  {canRelease && (
                    <button
                      onClick={() => {
                        const r = reason();
                        if (r) act(() => send("POST", "/stock/release", { batch_id: id, study_id: a.study_id, plan_lot: a.plan_lot, device_type: a.device_type, units: a.units, reason: r }));
                      }}
                    >
                      {t("stock.release")}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {canAssign && (
        <div className="toolbar">
          <select value={form.study_id} onChange={(e) => setForm({ ...form, study_id: e.target.value })}>
            <option value="">{t("stock.study")}</option>
            {studies.data?.map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}
          </select>
          <input value={form.plan_lot} onChange={(e) => setForm({ ...form, plan_lot: e.target.value })} placeholder={t("orders.lot")} />
          <input value={form.device_type} onChange={(e) => setForm({ ...form, device_type: e.target.value })} placeholder={t("material.device")} />
          <input type="number" min={0} step="any" value={form.units} onChange={(e) => setForm({ ...form, units: e.target.value })} placeholder={t("stock.units")} />
          <button disabled={!form.study_id || !Number(form.units)} onClick={() => act(() => send("POST", "/stock/assign", body()))}>{t("stock.assign")}</button>
        </div>
      )}

      {canCorrect && (
        <div className="toolbar">
          <input type="date" value={expiry} onChange={(e) => setExpiry(e.target.value)} title={t("stock.newExpiry")} />
          <input type="date" value={bulk} onChange={(e) => setBulk(e.target.value)} title={t("stock.newBulk")} />
          <button
            disabled={!expiry && !bulk}
            onClick={() => {
              const r = reason();
              if (!r) return;
              const patch: Record<string, unknown> = { reason: r };
              if (expiry) patch.expiry_date = expiry;
              if (bulk) patch.bulk_manufacture_date = bulk;
              act(() => api("/stock/batches/" + id, { method: "PATCH", body: JSON.stringify(patch) }));
            }}
          >
            {t("stock.correct")}
          </button>
        </div>
      )}
      {msg && <p className={msg.ok ? undefined : "error"}>{msg.text}</p>}

      <h2>{t("stock.movements")}</h2>
      <table>
        <tbody>
          {data.movements.map((m) => (
            <tr key={m.id} className={m.reversed ? "muted" : undefined}>
              <td>{new Date(m.ts).toLocaleString()}</td>
              <td>{m.actor}</td>
              <td>{tr(`move.${m.kind}`)}</td>
              <td className="num">{m.delta_physical ? fmt(m.delta_physical) : ""}</td>
              <td className="num">{m.delta_assigned ? fmt(m.delta_assigned) : ""}</td>
              <td>{m.study_code} {m.plan_lot}</td>
              <td>{m.reason}</td>
              <td>
                {canRelease && !m.reversed && ["receipt", "assign", "release"].includes(m.kind) && (
                  <button
                    onClick={() => {
                      const r = reason();
                      if (r) act(() => send("POST", `/stock/movements/${m.id}/reverse`, { reason: r }));
                    }}
                  >
                    {t("stock.reverse")}
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
