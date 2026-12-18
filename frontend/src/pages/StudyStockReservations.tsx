import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, send, type ReservableBatch, type ReservationLine } from "../api";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

const fmt = (n: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 }).format(n);
const amount = (line: ReservationLine, units: number) => `${fmt(units)} ${line.material_unit}`;
const suggestion = (line: ReservationLine, batch: ReservableBatch) =>
  Math.min(line.uncovered_after_orders, batch.free_units);
const lineKey = (line: ReservationLine) => JSON.stringify([line.article_id, line.device_type, line.plan_lot]);

function ReservationDialog({ line, onClose, onReserve }: {
  line: ReservationLine;
  onClose: () => void;
  onReserve: (batchId: number, units: number) => Promise<void>;
}) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  const [batchId, setBatchId] = useState(line.batches[0].id);
  const [quantity, setQuantity] = useState(() => String(suggestion(line, line.batches[0]) || ""));
  const [pending, setPending] = useState(false);
  const batch = line.batches.find((item) => item.id === batchId)!;
  const max = Math.min(line.missing_units, batch.free_units);
  const units = Number(quantity);
  const valid = units > 0 && units <= max;
  const surplus = valid ? Math.max(0, units - line.uncovered_after_orders) : 0;

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid || pending) return;
    setPending(true);
    await onReserve(batchId, units);
  }

  return (
    <dialog
      ref={dialog}
      className="reservation-dialog"
      aria-labelledby="stock-reservation-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!pending) onClose();
      }}
    >
      <h2 id="stock-reservation-title">{t("reservation.dialogTitle")}</h2>
      <p>{line.article_no} – {line.article_name} · {line.device_type || "–"} · {line.plan_lot}</p>
      <p>{t("cover.missing")}: {amount(line, line.missing_units)} · {t("cover.open")}: {amount(line, line.open_order_units)}</p>
      <form className="form" onSubmit={submit}>
        <label className="wide">
          {t("stock.lot")}
          <select
            disabled={pending}
            value={batchId}
            onChange={(event) => {
              const next = line.batches.find((item) => item.id === Number(event.target.value))!;
              setBatchId(next.id);
              setQuantity(String(suggestion(line, next) || ""));
            }}
          >
            {line.batches.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label} · {t("stock.expiry")} {item.expiry_date} · {amount(line, item.free_units)} · {item.locations.join(", ") || "–"}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("reservation.quantity")} ({line.material_unit})
          <input type="number" step="any" min={0} max={max} required value={quantity}
            disabled={pending} onChange={(event) => setQuantity(event.target.value)} />
        </label>
        <div className="wide">
          {t("stock.freeUsable")}: {amount(line, batch.free_units)} · {t("reservation.maximum")}: {amount(line, max)}
          {surplus > 0 && <p className="warn">{t("reservation.surplus")} {amount(line, surplus)}.</p>}
        </div>
        <div className="actions">
          <button type="button" disabled={pending} onClick={onClose}>{t("common.cancel")}</button>
          <button type="submit" disabled={!valid || pending}>{t("stock.assign")}</button>
        </div>
      </form>
    </dialog>
  );
}

export default function StudyStockReservations({ studyId, version, dirty, onReserved }: {
  studyId: number;
  version: number;
  dirty: boolean;
  onReserved: () => void;
}) {
  const { t, tr } = useI18n();
  const path = `/stock/studies/${studyId}/reservations`;
  const { data: lines, error, reload } = useFetch<ReservationLine[]>(`${path}?v=${version}`);
  const [selected, setSelected] = useState<ReservationLine | null>(null);
  const [refreshing, setRefreshing] = useState<ReservationLine[] | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const updating = refreshing !== null && refreshing === lines;

  async function reserve(batchId: number, units: number) {
    if (!selected || dirty) return;
    setMessage(null);
    try {
      await send("POST", path, {
        batch_id: batchId, article_id: selected.article_id, device_type: selected.device_type,
        plan_lot: selected.plan_lot, units,
      });
      setMessage({ ok: true, text: t("reservation.saved") });
      onReserved();
    } catch (e) {
      let text = (e as Error).message;
      if (e instanceof ApiError) {
        try {
          const { code } = JSON.parse(e.detail);
          const key = `delivery.err.${code}`;
          if (code && tr(key) !== key) text = tr(key);
        } catch {
          // Use the server message if it has no structured error code.
        }
      }
      setMessage({ ok: false, text });
    } finally {
      setSelected(null);
      setRefreshing(lines);
      reload();
    }
  }

  return (
    <section className="card">
      <h3>{t("reservation.title")}</h3>
      {dirty && <p className="muted">{t("reservation.saveDesign")}</p>}
      {message && <p role={message.ok ? "status" : "alert"} className={message.ok ? undefined : "error"}>{message.text}</p>}
      {error && <p role="alert" className="error">{error} <button onClick={reload}>{t("reservation.refresh")}</button></p>}
      {!lines && !error && <p>{t("common.loading")}</p>}
      {lines?.length === 0 && <p>{t("reservation.none")}</p>}
      {!!lines?.length && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">{t("material.article")}</th>
                <th scope="col">{t("material.device")}</th>
                <th scope="col">{t("demand.lot")}</th>
                <th scope="col" className="num">{t("cover.missing")}</th>
                <th scope="col" className="num">{t("cover.open")}</th>
                <th scope="col" className="num">{t("stock.freeUsable")}</th>
                <th scope="col" className="num">{t("orders.calculated")}</th>
                <th scope="col">{t("reservation.action")}</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => {
                const first = line.batches[0];
                return (
                  <tr key={lineKey(line)}>
                    <td>{line.article_no} – {line.article_name}</td>
                    <td>{line.device_type || "–"}</td>
                    <td>{line.plan_lot}</td>
                    <td className="num">{amount(line, line.missing_units)}</td>
                    <td className="num">{amount(line, line.open_order_units)}</td>
                    <td className="num">{amount(line, line.free_units)}</td>
                    <td className="num">{first ? amount(line, suggestion(line, first)) : "–"}</td>
                    <td>
                      {first ? (
                        <button disabled={dirty || updating || !!error} onClick={() => setSelected(line)}>{t("stock.assign")}</button>
                      ) : <span className="muted">{t("reservation.noBatch")}</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {selected && <ReservationDialog line={selected} onClose={() => setSelected(null)} onReserve={reserve} />}
    </section>
  );
}
