import { Fragment } from "react";
import type { Demand } from "../api";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

const fmt = (n: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 }).format(n);

const DET_LABELS: Record<string, string> = {
  sample: "det.samples",
  positive_control: "det.positive_controls",
  negative_control: "det.negative_controls",
  calibrator: "det.calibrator",
  curve_control: "det.curve_controls",
};

export default function DemandPanel({ studyId, version, dirty }: { studyId: number; version: number; dirty: boolean }) {
  const { t, tr } = useI18n();
  const { data, error } = useFetch<Demand>(`/studies/${studyId}/demand?v=${version}`);

  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>{t("common.loading")}</p>;

  const issueText = (i: Demand["issues"][number]) => {
    const detail = [i.ref, i.field ? tr(DET_LABELS[i.field] ?? i.field) : ""].filter(Boolean).join(" – ");
    return `${tr(`demand.issue.${i.code}`)}${detail ? `: ${detail}` : ""}`;
  };

  return (
    <section className="card">
      <h2>{t("demand.title")}{dirty && " *"}</h2>
      <p className="muted">{t("demand.saved")}</p>
      {data.issues.length > 0 && (
        <>
          <p>{t("demand.incomplete")}</p>
          <ul className="items">
            {data.issues.map((i, n) => <li key={n} className={i.blocking ? "error" : "muted"}>{issueText(i)}</li>)}
          </ul>
        </>
      )}
      {data.lines.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>{t("material.article")}</th>
                <th>{t("material.device")}</th>
                <th>{t("demand.lot")}</th>
                <th className="num">{t("demand.base")}</th>
                <th className="num">{t("demand.buffered")}</th>
                <th className="num">{t("demand.dead")}</th>
                <th className="num">{t("demand.units")}</th>
                <th className="num">{t("demand.packages")}</th>
                <th className="num">{t("demand.quantity")}</th>
              </tr>
            </thead>
            <tbody>
              {data.lines.map((l, n) => (
                <Fragment key={n}>
                  {l.lots.map((lot, k) => (
                    <tr key={k}>
                      {k === 0 && (
                        <>
                          <td rowSpan={l.lots.length + (l.lots.length > 1 ? 1 : 0)}>
                            {l.article_no} – {l.name}<br /><small>{tr(`reagent.${l.role}`)}</small>
                          </td>
                          <td rowSpan={l.lots.length + (l.lots.length > 1 ? 1 : 0)}>{l.device_type}</td>
                        </>
                      )}
                      <td>{lot.plan_lot}</td>
                      <td className="num">{fmt(lot.base_consumption)}</td>
                      <td className="num">{fmt(lot.buffered_consumption)}</td>
                      <td className="num">{fmt(lot.dead_volume_added)}</td>
                      <td className="num">{fmt(lot.material_units)}</td>
                      <td className="num">{fmt(lot.packages)}</td>
                      <td className="num"><strong>{fmt(lot.quantity)}</strong> {l.quantity_unit}</td>
                    </tr>
                  ))}
                  {l.lots.length > 1 && (
                    <tr className="total">
                      <td>{t("demand.sum")}</td>
                      <td colSpan={3} />
                      <td className="num">{fmt(l.material_units)}</td>
                      <td className="num">{fmt(l.packages)}</td>
                      <td className="num">{fmt(l.quantity)} {l.quantity_unit}</td>
                    </tr>
                  )}
                  {!l.complete && (
                    <tr className="muted">
                      <td>{l.article_no} – {l.name}</td>
                      <td>{l.device_type}</td>
                      <td colSpan={7}>–</td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
