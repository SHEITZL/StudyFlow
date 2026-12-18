import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, send, type Order, type Proposal } from "../api";
import { useCan } from "../auth";
import { useI18n } from "../i18n";
import HelpColumnHeader from "../components/HelpColumnHeader";

const fmt = (n: number | null | undefined) => (n == null ? "–" : new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 }).format(n));

export default function OrderNewPage() {
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const ids = (params.get("studies") ?? "").split(",").map(Number).filter(Boolean);
  const canCreate = useCan("RM-28");
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [followUp, setFollowUp] = useState(false);
  const [comment, setComment] = useState("");

  useEffect(() => {
    if (ids.length === 0) return;
    send<Proposal>("POST", "/orders/preview", { study_ids: ids })
      .then(setProposal)
      .catch((e: Error) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params]);

  async function create() {
    setError(null);
    try {
      const order = await api<Order>("/orders", {
        method: "POST",
        body: JSON.stringify({ study_ids: ids, follow_up: followUp, comment }),
      });
      nav(`/orders/${order.id}`);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (ids.length === 0) return <p>{t("orders.selectHint")}</p>;
  if (!proposal) return error ? <p className="error">{error}</p> : <p>{t("common.loading")}</p>;

  const orderable = proposal.studies.filter((s) => s.orderable);
  const hasDemand = proposal.lines.some((l) => l.calculated_quantity > 0);

  return (
    <>
      <p><button onClick={() => nav("/")}>{t("common.back")}</button></p>
      <h1>{t("orders.overview")}</h1>

      <section className="card">
        <h2>{t("orders.studies")}</h2>
        <table>
          <thead>
            <tr>
              <HelpColumnHeader help={t("orderHelp.studyCode")}>{t("studies.code")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.studyStatus")}>{t("common.status")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.studyOwner")}>{t("studies.owner")}</HelpColumnHeader>
              <HelpColumnHeader help={t("orderHelp.plannedStart")}>{t("studies.plannedStart")}</HelpColumnHeader>
              <th />
            </tr>
          </thead>
          <tbody>
            {proposal.studies.map((s) => (
              <tr key={s.id} className={s.orderable ? undefined : "muted"}>
                <td>{s.code}</td>
                <td>{tr(`status.${s.status}`)}</td>
                <td>{s.owner}</td>
                <td>{s.planned_start}</td>
                <td className={s.orderable ? undefined : "error"}>{s.reason ? tr(`order.reason.${s.reason}`) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {proposal.lines.length > 0 && (
        <>
          <section className="card">
            <h2>{t("orders.perArticle")}</h2>
            <table>
              <thead>
                <tr>
                  <HelpColumnHeader help={t("orderHelp.article")}>{t("material.article")}</HelpColumnHeader>
                  <HelpColumnHeader help={t("orderHelp.unit")}>{t("orders.unit")}</HelpColumnHeader>
                  <HelpColumnHeader className="num" help={t("orderHelp.calculatedTotal")}>{t("orders.calculated")}</HelpColumnHeader>
                  <HelpColumnHeader className="num" help={t("orderHelp.liters")}>{t("orders.liters")}</HelpColumnHeader>
                  <HelpColumnHeader help={t("orderHelp.studies")}>{t("orders.studies")}</HelpColumnHeader>
                </tr>
              </thead>
              <tbody>
                {proposal.articles.map((a) => (
                  <tr key={`${a.article_no}|${a.quantity_unit}`}>
                    <td>{a.article_no} – {a.article_name}</td>
                    <td>{a.quantity_unit}</td>
                    <td className="num"><strong>{fmt(a.quantity)}</strong></td>
                    <td className="num">{fmt(a.liters)}</td>
                    <td>{a.studies.join(", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="card">
            <h2>{t("orders.positions")}</h2>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <HelpColumnHeader help={t("orderHelp.studyCode")}>{t("studies.code")}</HelpColumnHeader>
                    <HelpColumnHeader help={t("orderHelp.article")}>{t("material.article")}</HelpColumnHeader>
                    <HelpColumnHeader help={t("orderHelp.device")}>{t("material.device")}</HelpColumnHeader>
                    <HelpColumnHeader help={t("orderHelp.lot")}>{t("orders.lot")}</HelpColumnHeader>
                    <HelpColumnHeader className="num" help={t("orderHelp.demand")}>{t("orders.demand")}</HelpColumnHeader>
                    <HelpColumnHeader className="num" help={t("orderHelp.covered")}>{t("orders.covered")}</HelpColumnHeader>
                    <HelpColumnHeader className="num" help={t("orderHelp.calculated")}>{t("orders.calculated")}</HelpColumnHeader>
                    <HelpColumnHeader help={t("orderHelp.unit")}>{t("orders.unit")}</HelpColumnHeader>
                    <HelpColumnHeader help={t("orderHelp.neededBy")}>{t("orders.neededBy")}</HelpColumnHeader>
                    <HelpColumnHeader help={t("orderHelp.orderBy")}>{t("orders.orderBy")}</HelpColumnHeader>
                  </tr>
                </thead>
                <tbody>
                  {proposal.lines.map((l, i) => (
                    <tr key={i} className={l.calculated_quantity === 0 ? "muted" : undefined}>
                      <td>{l.study_code}</td>
                      <td>{l.article_no} – {l.article_name}</td>
                      <td>{l.device_type}</td>
                      <td>{l.plan_lot}</td>
                      <td className="num">{fmt(l.demand_quantity)}</td>
                      <td className="num">{fmt(l.covered_quantity)}</td>
                      <td className="num"><strong>{fmt(l.calculated_quantity)}</strong></td>
                      <td>{l.quantity_unit}</td>
                      <td>{l.needed_by}</td>
                      <td>{l.order_by ?? (l.lead_time_days == null ? "–" : "")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      {error && <p className="error">{error}</p>}
      {canCreate && orderable.length > 0 && (
        <section className="card form">
          <label className="check">
            <input type="checkbox" checked={followUp} onChange={(e) => setFollowUp(e.target.checked)} />
            {t("orders.followUp")}
          </label>
          <label className="wide">
            {t("orders.comment")}
            <textarea value={comment} onChange={(e) => setComment(e.target.value)} />
          </label>
          {!hasDemand && <p className="muted wide">{t("orders.noDemand")}</p>}
          <div className="actions">
            <button disabled={!hasDemand || orderable.length !== proposal.studies.length} onClick={create}>
              {t("orders.create")}
            </button>
          </div>
        </section>
      )}
    </>
  );
}
