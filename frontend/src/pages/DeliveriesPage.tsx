import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { type DeliveryDetail, type DeliveryListItem } from "../api";
import { useCan } from "../auth";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";
import { DeliveryImportPreview, ImportPanel } from "./DeliveryImportPage";

export function DeliveriesPage() {
  const { t } = useI18n();
  const nav = useNavigate();
  const canBook = useCan("RM-33");
  const { data, error } = useFetch<DeliveryListItem[]>("/deliveries");
  const [previewFile, setPreviewFile] = useState<File | null>(null);

  if (previewFile) return <DeliveryImportPreview file={previewFile} onCancel={() => setPreviewFile(null)} />;

  return (
    <>
      <h1>{t("delivery.title")}</h1>
      {canBook && <p><button onClick={() => nav("/deliveries/new")}>{t("delivery.new")}</button></p>}
      <ImportPanel onPreview={setPreviewFile} />
      <h2>{t("import.deliveriesTitle")}</h2>
      {error && <p className="error">{error}</p>}
      {data && (
        <table>
          <thead>
            <tr>
              <th>{t("delivery.no")}</th>
              <th>{t("delivery.date")}</th>
              <th>{t("delivery.reference")}</th>
              <th>{t("material.article")}</th>
              <th className="num">{t("delivery.positions")}</th>
              <th>{t("delivery.receivedBy")}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((d) => (
              <tr key={d.id} className="clickable" onClick={() => nav(`/deliveries/${d.id}`)}>
                <td>{d.delivery_no}</td>
                <td>{d.delivered_on}</td>
                <td>{d.reference}</td>
                <td>{d.articles.join(", ")}</td>
                <td className="num">{d.positions}</td>
                <td>{d.received_by}</td>
              </tr>
            ))}
            {data.length === 0 && (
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

export function DeliveryPage() {
  const { id } = useParams();
  const { t } = useI18n();
  const nav = useNavigate();
  const { data, error } = useFetch<DeliveryDetail>(`/deliveries/${id}`);
  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>{t("common.loading")}</p>;
  return (
    <>
      <p><button onClick={() => nav("/deliveries")}>{t("common.back")}</button></p>
      <h1>{data.delivery_no} <small>{data.delivered_on} · {data.received_by}</small></h1>
      {data.reference && <p>{t("delivery.reference")}: {data.reference}</p>}
      <table>
        <thead>
          <tr>
            <th>{t("material.article")}</th>
            <th>{t("stock.lot")}</th>
            <th className="num">{t("delivery.quantity")}</th>
            <th className="num">{t("stock.units")}</th>
            <th>{t("stock.expiry")}</th>
            <th>{t("delivery.location")}</th>
            <th>{t("delivery.allocation")}</th>
          </tr>
        </thead>
        <tbody>
          {data.lines.map((l) => (
            <tr key={l.id}>
              <td>{l.article_no} – {l.article_name}</td>
              <td>{l.lot}</td>
              <td className="num">{l.quantity} {l.unit}</td>
              <td className="num">{l.material_units}</td>
              <td>{l.expiry_date}</td>
              <td>{l.location}</td>
              <td>
                {l.allocations.map((a, i) => (
                  <div key={i} className={a.reversed ? "muted" : undefined}>
                    {a.study_code} · {a.plan_lot} · {a.units}
                  </div>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
