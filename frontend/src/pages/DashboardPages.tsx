import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import type { Group, Kpis, OpenAssignments, OrderKpis, StockKpis, StudySummary } from "../api";
import { useMe } from "../auth";
import { useI18n, type MessageKey } from "../i18n";
import { useFetch } from "../useFetch";

function Tiles({ items }: { items: [MessageKey, number | undefined][] }) {
  const { t } = useI18n();
  return (
    <div className="kpis">
      {items.map(([key, value]) => (
        <div key={key} className="kpi">
          <div className="value">{value ?? "–"}</div>
          <div className="label">{t(key)}</div>
        </div>
      ))}
    </div>
  );
}

// --- Gemeinsame offene Zuordnungsliste ----------------------------------------------------------------


const NO_FILTER = { kind: "", missing: "", study_id: "", q: "", date_from: "", date_to: "" };

export function OpenAssignmentsPage() {
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const [filters, setFilters] = useState(NO_FILTER);
  const set = (p: Partial<typeof NO_FILTER>) => setFilters({ ...filters, ...p });
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([k, v]) => v && params.set(k, v));
  const { data, error } = useFetch<OpenAssignments>(`/open-assignments?${params}`);
  const studies = useFetch<StudySummary[]>("/studies?archive=active");

  return (
    <>
      <h1>{t("assign.title")}</h1>
      <p className="muted">{t("assign.help")}</p>
      <Tiles
        items={[
          ["kpi.openRows", data?.kpis.open_rows],
          ["kpi.incompleteRows", data?.kpis.incomplete],
          ["kpi.readyRows", data?.kpis.ready],
          ["kpi.deliveryImports", data?.kpis.delivery_imports],
          ["kpi.resultImports", data?.kpis.result_imports],
        ]}
      />

      <div className="card form filters">
        <label>
          {t("assign.kind")}
          <select value={filters.kind} onChange={(e) => set({ kind: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {["delivery", "result"].map((k) => <option key={k} value={k}>{tr(`assign.kind.${k}`)}</option>)}
          </select>
        </label>
        <label>
          {t("assign.missing")}
          <select value={filters.missing} onChange={(e) => set({ missing: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {[...(data?.missing_types ?? []), "none"].map((m) => <option key={m} value={m}>{tr(`assign.missing.${m}`)}</option>)}
          </select>
        </label>
        <label>
          {t("result.study")}
          <select value={filters.study_id} onChange={(e) => set({ study_id: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {(studies.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}
          </select>
        </label>
        <label>
          {t("assign.search")}
          <input value={filters.q} onChange={(e) => set({ q: e.target.value })} />
        </label>
        <label>
          {t("assign.from")}
          <input type="date" value={filters.date_from} onChange={(e) => set({ date_from: e.target.value })} />
        </label>
        <label>
          {t("assign.to")}
          <input type="date" value={filters.date_to} onChange={(e) => set({ date_to: e.target.value })} />
        </label>
        <div className="actions">
          <button onClick={() => setFilters(NO_FILTER)}>{t("filter.reset")}</button>
        </div>
      </div>

      {error && <p className="error">{error}</p>}
      {!data && !error && <p>{t("common.loading")}</p>}
      {data && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>{t("assign.kind")}</th>
                <th>{t("assign.file")}</th>
                <th>{t("assign.ref")}</th>
                <th>{t("assign.value")}</th>
                <th>{t("result.study")}</th>
                <th>{t("assign.missing")}</th>
                <th>{t("assign.status")}</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((i) => (
                <tr
                  key={`${i.kind}-${i.row_id}`} className="clickable"
                  onClick={() => nav(i.kind === "delivery" ? `/deliveries/imports/${i.import_id}` : `/results/${i.import_id}`)}
                >
                  <td>{tr(`assign.kind.${i.kind}`)}</td>
                  <td>{i.filename}</td>
                  <td>{i.ref}{i.run_id && ` · ${i.run_id}`}</td>
                  <td>{i.value}</td>
                  <td>{i.study_code}</td>
                  <td>{i.missing.map((m) => tr(`assign.missing.${m}`)).join(", ")}</td>
                  <td className={i.ready ? undefined : "warn"}>{i.ready ? t("assign.ready") : t("assign.incomplete")}</td>
                </tr>
              ))}
              {data.items.length === 0 && (
                <tr>
                  <td colSpan={7}>{t("common.none")}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

// --- Übersicht über alle Ansichten ---------------------------------------------------------------------


export function DashboardPage() {
  const { t } = useI18n();
  const me = useMe().user;
  const [search, setSearch] = useSearchParams();
  const groups = useFetch<Group[]>("/groups");
  // Ohne Angabe in der Adresse gilt die Standardgruppe des Benutzers; "all" zeigt alle Gruppen
  const param = search.get("group");
  const group = param === "all" ? "" : (param ?? (me.group_id ? String(me.group_id) : ""));
  const q = group ? `?group_id=${group}` : "";
  const studies = useFetch<Kpis>(`/studies/summary${q}`);
  const orders = useFetch<OrderKpis>(`/orders/summary${q}`);
  const stock = useFetch<StockKpis>(`/stock/summary${q}`);
  const assignments = useFetch<OpenAssignments>(`/open-assignments${q}`);
  const link = (path: string) => (group ? `${path}?group=${group}` : `${path}?group=all`);

  return (
    <>
      <h1>{t("dash.title")}</h1>
      <div className="toolbar">
        <label>
          {t("dash.group")}{" "}
          <select value={group} onChange={(e) => setSearch({ group: e.target.value || "all" })}>
            <option value="">{t("dash.allGroups")}</option>
            {groups.data?.map((g) => <option key={g.id} value={g.id}>{g.code}</option>)}
          </select>
        </label>
        {group && <span className="muted">{t("dash.groupHint")}</span>}
      </div>
      <section className="card">
        <h2>{t("dash.studies")}</h2>
        <Tiles items={[["kpi.studies", studies.data?.studies], ["kpi.ready", studies.data?.ready_to_start], ["kpi.running", studies.data?.running], ["kpi.archived", studies.data?.archived]]} />
        <Link to={link("/")}>{t("dash.open")}</Link>
      </section>
      <section className="card">
        <h2>{t("dash.orders")}</h2>
        <Tiles items={[["kpi.orders", orders.data?.orders], ["kpi.openOrders", orders.data?.open_orders], ["kpi.openPositions", orders.data?.open_positions], ["kpi.overduePositions", orders.data?.overdue_positions]]} />
        <Link to={link("/orders")}>{t("dash.open")}</Link>
      </section>
      <section className="card">
        <h2>{t("dash.stock")}</h2>
        <Tiles items={[["kpi.batches", stock.data?.batches], ["kpi.freeUsable", stock.data?.with_free_usable_stock], ["kpi.exp30", stock.data?.expiring_30], ["kpi.expired", stock.data?.expired]]} />
        <Link to="/stock">{t("dash.open")}</Link>
      </section>
      <section className="card">
        <h2>{t("dash.assignments")}</h2>
        <Tiles
          items={[
            ["kpi.openRows", assignments.data?.kpis.open_rows], ["kpi.incompleteRows", assignments.data?.kpis.incomplete],
            ["kpi.deliveryImports", assignments.data?.kpis.delivery_imports], ["kpi.resultImports", assignments.data?.kpis.result_imports],
          ]}
        />
        <Link to="/assignments">{t("dash.open")}</Link>
      </section>
    </>
  );
}
