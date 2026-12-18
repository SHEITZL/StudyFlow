import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { send, type Order, type OrderLine } from "../api";
import { useCan } from "../auth";
import { useI18n } from "../i18n";
import HelpColumnHeader from "../components/HelpColumnHeader";
import { useFetch } from "../useFetch";

const fmt = (n: number | null | undefined) => (n == null ? "–" : new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 }).format(n));

export default function OrderPage() {
  const { id } = useParams();
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const canExport = useCan("RM-27");
  const { data, error, reload } = useFetch<Order>(`/orders/${id}`);
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const [notify, setNotify] = useState<string[]>([]);
  const [externalRef, setExternalRef] = useState("");
  const [comment, setComment] = useState("");
  const [requester, setRequester] = useState(() => localStorage.getItem("form.requester") ?? "");
  const [department, setDepartment] = useState(() => localStorage.getItem("form.department") ?? "");
  const [phone, setPhone] = useState(() => localStorage.getItem("form.phone") ?? "");

  useEffect(() => {
    if (data) {
      setExternalRef(data.external_ref);
      setComment(data.comment);
    }
  }, [data]);

  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>{t("common.loading")}</p>;

  async function run(fn: () => Promise<Order>) {
    setMessage(null);
    try {
      const updated = await fn();
      setNotify(updated.notify_owners);
      reload();
    } catch (e) {
      setMessage({ text: (e as Error).message, ok: false });
    }
  }

  const patchLine = (line: OrderLine, patch: Record<string, unknown>) =>
    run(() => send<Order>("PATCH", `/orders/${data.id}/lines/${line.id}`, patch));

  const status = (to: string) => {
    if (to === "form_sent" && !window.confirm(t("orders.confirmSend"))) return;
    run(() => send<Order>("POST", `/orders/${data.id}/status`, { to, confirm: true, external_ref: externalRef }));
  };

  const saveHeader = () => run(() => send<Order>("PATCH", `/orders/${data.id}`, { external_ref: externalRef, comment }));

  const download = async (format: "form" | "list") => {
    setMessage(null);
    localStorage.setItem("form.requester", requester);
    localStorage.setItem("form.department", department);
    localStorage.setItem("form.phone", phone);
    const query = new URLSearchParams({ format, requester, department, phone });
    const res = await fetch(`/api/orders/${data.id}/export?${query}`);
    if (!res.ok) {
      let detail = res.statusText;
      try {
        detail = (await res.json()).detail;
      } catch {
        /* Antwort ohne JSON */
      }
      setMessage({ text: typeof detail === "string" ? tr(`orders.err.${detail}`) : String(detail), ok: false });
      return;
    }
    const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? `${data.order_no}`;
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <>
      <p><button onClick={() => nav("/orders")}>{t("common.back")}</button></p>
      <h1>
        {data.order_no} <small>{tr(`order.${data.kind}`)} · {tr(`order.${data.status}`)} · {tr(`delivery.state.${data.delivery_state}`)}</small>
      </h1>

      {notify.length > 0 && <p className="error">{t("orders.notify")} {notify.join(", ")}</p>}

      <section className="card form">
        <label>
          {t("orders.external")}
          <input value={externalRef} onChange={(e) => setExternalRef(e.target.value)} />
        </label>
        <label>
          {t("orders.studies")}
          <input disabled value={data.studies.join(", ")} />
        </label>
        <label className="wide">
          {t("orders.comment")}
          <textarea value={comment} onChange={(e) => setComment(e.target.value)} />
        </label>
        <div className="actions">
          <button onClick={saveHeader}>{t("common.save")}</button>
        </div>
      </section>

      <section className="card">
        <h2>{t("orders.positions")}</h2>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <HelpColumnHeader help={t("orderHelp.studyCode")}>{t("studies.code")}</HelpColumnHeader>
                <HelpColumnHeader help={t("orderHelp.article")}>{t("material.article")}</HelpColumnHeader>
                <HelpColumnHeader help={t("orderHelp.lot")}>{t("orders.lot")}</HelpColumnHeader>
                <HelpColumnHeader className="num" help={t("orderHelp.demand")}>{t("orders.demand")}</HelpColumnHeader>
                <HelpColumnHeader className="num" help={t("orderHelp.covered")}>{t("orders.covered")}</HelpColumnHeader>
                <HelpColumnHeader className="num" help={t("orderHelp.calculated")}>{t("orders.calculated")}</HelpColumnHeader>
                <HelpColumnHeader help={t("orderHelp.manual")}>{t("orders.manual")}</HelpColumnHeader>
                <HelpColumnHeader className="num" help={t("orderHelp.ordered")}>{t("orders.ordered")}</HelpColumnHeader>
                <HelpColumnHeader className="num" help={t("orderHelp.delivered")}>{t("orders.delivered")}</HelpColumnHeader>
                <HelpColumnHeader className="num" help={t("orderHelp.openQty")}>{t("orders.openQty")}</HelpColumnHeader>
                <HelpColumnHeader className="num" help={t("orderHelp.shortfall")}>{t("orders.shortfall")}</HelpColumnHeader>
                <HelpColumnHeader help={t("orderHelp.unit")}>{t("orders.unit")}</HelpColumnHeader>
                <HelpColumnHeader help={t("orderHelp.neededBy")}>{t("orders.neededBy")}</HelpColumnHeader>
                <HelpColumnHeader help={t("orderHelp.orderBy")}>{t("orders.orderBy")}</HelpColumnHeader>
                <HelpColumnHeader help={t("orderHelp.notes")}>{t("orders.notes")}</HelpColumnHeader>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.lines.map((l) => (
                <tr key={l.id} className={l.overdue ? "overdue" : undefined}>
                  <td>{l.study_code}</td>
                  <td>{l.article_no} – {l.article_name}</td>
                  <td>{l.plan_lot}</td>
                  <td className="num">{fmt(l.demand_quantity)}</td>
                  <td className="num">{fmt(l.covered_quantity)}</td>
                  <td className="num">{fmt(l.calculated_quantity)}</td>
                  <td>
                    <input
                      type="number" min={0} step="any" className="narrow" key={`${l.id}-${l.manual_quantity}`}
                      defaultValue={l.manual_quantity ?? ""}
                      onBlur={(e) => {
                        const v = e.target.value === "" ? null : Number(e.target.value);
                        if (v !== l.manual_quantity) patchLine(l, { manual_quantity: v });
                      }}
                    />
                  </td>
                  <td className="num"><strong>{fmt(l.ordered_quantity)}</strong></td>
                  <td className="num">{fmt(l.delivered_quantity)}</td>
                  <td className="num">{l.closed ? <span className="muted" title={l.closed_reason}>{t("orders.closed")}</span> : fmt(l.open_quantity)}</td>
                  <td className={`num${l.shortfall > 0 ? " error" : ""}`}>{fmt(l.shortfall)}</td>
                  <td>{l.quantity_unit}</td>
                  <td>
                    <input
                      type="date" key={`${l.id}-${l.needed_by}`} defaultValue={l.needed_by ?? ""}
                      onBlur={(e) => e.target.value !== (l.needed_by ?? "") && patchLine(l, { needed_by: e.target.value || null })}
                    />
                  </td>
                  <td>{l.order_by ?? "–"}{l.overdue && <span className="error"> ({t("orders.overdue")})</span>}</td>
                  <td>
                    <input
                      key={`${l.id}-${l.notes}`} defaultValue={l.notes}
                      onBlur={(e) => e.target.value !== l.notes && patchLine(l, { notes: e.target.value })}
                    />
                  </td>
                  <td>
                    {data.status === "form_sent" && !l.closed && l.open_quantity > 0 && (
                      <button
                        onClick={() => {
                          const reason = (window.prompt(t("orders.closeReason")) ?? "").trim();
                          if (reason) run(() => send<Order>("POST", `/orders/${data.id}/lines/${l.id}/close`, { reason }));
                        }}
                      >
                        {t("orders.closeLine")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <h2>{t("orders.perStudy")}</h2>
        <table>
          <tbody>
            {data.study_totals.map((s, i) => (
              <tr key={i}>
                <td>{s.study_code}</td>
                <td>{s.article_no}</td>
                <td>{s.device_type}</td>
                <td className="num">{fmt(s.calculated)}</td>
                <td className="num"><strong>{fmt(s.ordered)}</strong></td>
                <td>{s.quantity_unit}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <h2>{t("orders.perArticle")}</h2>
        <table>
          <tbody>
            {data.articles.map((a) => (
              <tr key={`${a.article_no}|${a.quantity_unit}`}>
                <td>{a.article_no} – {a.article_name}</td>
                <td className="num"><strong>{fmt(a.quantity)}</strong></td>
                <td>{a.quantity_unit}</td>
                <td>{a.studies.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {message && <p className={message.ok ? undefined : "error"}>{message.text}</p>}
      <div className="toolbar">
        {data.status === "draft" && <button onClick={() => status("form_filled")}>{t("orders.markFilled")}</button>}
        {data.status === "form_filled" && (
          <>
            <button onClick={() => status("form_sent")}>{t("orders.markSent")}</button>
            <button onClick={() => status("draft")}>{t("orders.backToDraft")}</button>
          </>
        )}
        {canExport && <button onClick={() => download("form")}>{t("orders.exportForm")}</button>}
        {canExport && <button onClick={() => download("list")}>{t("orders.exportList")}</button>}
      </div>
      {canExport && (
        <div className="toolbar">
          <input value={requester} placeholder={t("orders.requester")} onChange={(e) => setRequester(e.target.value)} />
          <input value={department} placeholder={t("orders.department")} onChange={(e) => setDepartment(e.target.value)} />
          <input value={phone} placeholder={t("orders.phone")} onChange={(e) => setPhone(e.target.value)} />
        </div>
      )}
      <p className="muted">{t("orders.formNote")}</p>
    </>
  );
}
