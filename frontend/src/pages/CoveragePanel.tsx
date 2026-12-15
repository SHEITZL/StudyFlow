import type { Readiness, ReadinessLine } from "../api";
import { useI18n } from "../i18n";

const fmt = (n: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 }).format(n);

function Lines({ lines }: { lines: ReadinessLine[] }) {
  const { t } = useI18n();
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>{t("material.article")}</th>
            <th>{t("material.device")}</th>
            <th>{t("orders.lot")}</th>
            <th className="num">{t("cover.required")}</th>
            <th className="num">{t("cover.assigned")}</th>
            <th className="num">{t("cover.consumed")}</th>
            <th className="num">{t("cover.open")}</th>
            <th className="num">{t("cover.unusable")}</th>
            <th className="num">{t("cover.missing")}</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l, i) => (
            <tr key={i} className={l.missing_units > 0 ? undefined : "muted"}>
              <td>{l.article_no} – {l.article_name}</td>
              <td>{l.device_type}</td>
              <td>{l.plan_lot}</td>
              <td className="num">{fmt(l.required_units)}</td>
              <td className="num">{fmt(l.assigned_units)}</td>
              <td className="num">{fmt(l.consumed_units)}</td>
              <td className="num">{fmt(l.open_order_units)}</td>
              <td className="num">{l.unusable_units > 0 ? <span className="error">{fmt(l.unusable_units)}</span> : "0"}</td>
              <td className="num"><strong className={l.missing_units > 0 ? "error" : undefined}>{fmt(l.missing_units)}</strong></td>
            </tr>
          ))}
        </tbody>
      </table>
      <small className="muted">{t("cover.units")}</small>
      {lines.length === 0 && <p className="muted">{t("cover.none")}</p>}
    </div>
  );
}

export default function CoveragePanel({ readiness, materialStatus }: { readiness: Readiness; materialStatus: string }) {
  const { t, tr } = useI18n();
  return (
    <section className="card">
      <h2>
        {t("cover.title")} <small>{tr(`materialStatus.${materialStatus}`)}</small>
      </h2>
      <p className={readiness.ready ? undefined : "error"}>
        {tr(`start.${readiness.condition}`)}: {readiness.ready ? t("cover.ready") : t("cover.notReady")}
      </p>
      {readiness.next_run && (
        <>
          <h2>{t("cover.nextRun")}: {readiness.next_run.run_id}</h2>
          <Lines lines={readiness.next_run.lines} />
        </>
      )}
      <Lines lines={readiness.lines} />
    </section>
  );
}
