import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import type { Group, OrderKpis, OrderListItem } from "../api";
import { useI18n } from "../i18n";
import HelpColumnHeader from "../components/HelpColumnHeader";
import { useFetch } from "../useFetch";

const NO_FILTER = { q: "", status: "", kind: "", overdue: "", created_from: "", created_to: "", group_id: "", owner: "", needed_from: "", needed_to: "" };
type Filters = typeof NO_FILTER;

function formatOrderDate(timestamp: string): string {
  const date = new Date(timestamp);
  const year = String(date.getFullYear()).padStart(4, "0");
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export default function OrdersPage() {
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const [search] = useSearchParams();
  // Gruppenfilter aus der Übersicht übernehmen (?group=…)
  const [filters, setFilters] = useState<Filters>(() => {
    const g = search.get("group");
    return { ...NO_FILTER, group_id: g && g !== "all" ? g : "" };
  });
  const set = (patch: Partial<Filters>) => setFilters({ ...filters, ...patch });
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([k, v]) => v && params.set(k, v));
  const query = params.toString();
  const { data, error } = useFetch<OrderListItem[]>(`/orders?${query}`);
  const kpis = useFetch<OrderKpis>(`/orders/summary?${query}`);
  const groups = useFetch<Group[]>("/groups");

  return (
    <>
      <h1>{t("orders.title")}</h1>
      <p className="muted">{t("orders.selectHint")}</p>

      <div className="kpis">
        {([
          ["kpi.orders", kpis.data?.orders],
          ["kpi.drafts", kpis.data?.drafts],
          ["kpi.openOrders", kpis.data?.open_orders],
          ["kpi.openPositions", kpis.data?.open_positions],
          ["kpi.overduePositions", kpis.data?.overdue_positions],
        ] as const).map(([key, value]) => (
          <div key={key} className="kpi">
            <div className="value">{value ?? "–"}</div>
            <div className="label">{t(key)}</div>
          </div>
        ))}
      </div>

      <div className="card form filters">
        <label>
          {t("filter.orderSearch")}
          <input value={filters.q} onChange={(e) => set({ q: e.target.value })} />
        </label>
        <label>
          {t("filter.group")}
          <select value={filters.group_id} onChange={(e) => set({ group_id: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {(groups.data ?? []).map((g) => <option key={g.id} value={g.id}>{g.code}</option>)}
          </select>
        </label>
        <label>
          {t("filter.owner")}
          <input value={filters.owner} onChange={(e) => set({ owner: e.target.value })} />
        </label>
        <label>
          {t("common.status")}
          <select value={filters.status} onChange={(e) => set({ status: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {["draft", "form_filled", "form_sent"].map((s) => (
              <option key={s} value={s}>{tr(`order.${s}`)}</option>
            ))}
          </select>
        </label>
        <label>
          {t("orders.kind")}
          <select value={filters.kind} onChange={(e) => set({ kind: e.target.value })}>
            <option value="">{t("studies.any")}</option>
            {["initial", "follow_up"].map((k) => (
              <option key={k} value={k}>{tr(`order.${k}`)}</option>
            ))}
          </select>
        </label>
        <label>
          {t("orders.createdAt")} ({t("filter.startFrom")})
          <input type="date" value={filters.created_from} onChange={(e) => set({ created_from: e.target.value })} />
        </label>
        <label>
          {t("orders.createdAt")} ({t("filter.startTo")})
          <input type="date" value={filters.created_to} onChange={(e) => set({ created_to: e.target.value })} />
        </label>
        <label>
          {t("filter.neededFrom")}
          <input type="date" value={filters.needed_from} onChange={(e) => set({ needed_from: e.target.value })} />
        </label>
        <label>
          {t("filter.neededTo")}
          <input type="date" value={filters.needed_to} onChange={(e) => set({ needed_to: e.target.value })} />
        </label>
        <label className="check">
          <input type="checkbox" checked={filters.overdue === "true"} onChange={(e) => set({ overdue: e.target.checked ? "true" : "" })} />
          {t("orders.overdue")}
        </label>
        <div className="actions">
          <button onClick={() => setFilters(NO_FILTER)}>{t("filter.reset")}</button>
        </div>
      </div>

      {error && <p className="error">{error}</p>}
      {!data && !error && <p>{t("common.loading")}</p>}
      {data && (
        <table>
          <thead>
            <tr>
              <HelpColumnHeader help={t("orderHelp.no")}>{t("orders.no")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.external")}>{t("orders.external")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.kind")}>{t("orders.kind")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.status")}>{t("common.status")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.studies")}>{t("orders.studies")}</HelpColumnHeader>
              <HelpColumnHeader className="num" help={t("orderHelp.positions")}>{t("orders.positions")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.createdAt")}>{t("orders.createdAt")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.sentAt")}>{t("orders.sentAt")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.nextNeeded")}>{t("orders.nextNeeded")}</HelpColumnHeader>
            </tr>
          </thead>
          <tbody>
            {data.map((o) => (
              <tr key={o.id} className="clickable" onClick={() => nav(`/orders/${o.id}`)}>
                <td>{o.order_no}</td>
                <td>{o.external_ref}</td>
                <td>{tr(`order.${o.kind}`)}</td>
                <td>{tr(`order.${o.status}`)}</td>
                <td>{o.studies.join(", ")}</td>
                <td className="num">
                  {o.lines}
                  {o.overdue_lines > 0 && <span className="error"> ({o.overdue_lines} {t("orders.overdue")})</span>}
                </td>
                <td>{formatOrderDate(o.created_at)}</td>
                <td>{o.sent_at ? formatOrderDate(o.sent_at) : ""}</td>
                <td>{o.next_needed_by}</td>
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
