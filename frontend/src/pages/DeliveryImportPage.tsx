import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, send, type ImportDetail, type ImportRow, type ImportSummary, type OrderListItem } from "../api";
import { useCan } from "../auth";
import { useI18n, type MessageKey } from "../i18n";
import { useFetch } from "../useFetch";

type Explain = (key: string) => string;

const FIELDS: { key: keyof ImportRow["data"]; label: MessageKey; wide?: boolean }[] = [
  { key: "lot_fr", label: "delivery.lotFr" },
  { key: "lot_ua", label: "delivery.lotUa" },
  { key: "quantity", label: "delivery.quantity" },
  { key: "unit", label: "delivery.unit" },
  { key: "delivered_on", label: "delivery.date" },
  { key: "expiry_date", label: "delivery.expiry" },
  { key: "bulk_manufacture_date", label: "delivery.bulk" },
  { key: "location", label: "delivery.location" },
  { key: "reference", label: "delivery.reference" },
];
const DATE_FIELDS = new Set(["delivered_on", "expiry_date", "bulk_manufacture_date"]);
const SOURCE_LABELS: Record<string, MessageKey> = {
  article_no: "material.article", lot_fr: "delivery.lotFr", lot_ua: "delivery.lotUa", quantity: "delivery.quantity",
  unit: "delivery.unit", delivered_on: "delivery.date", expiry_date: "delivery.expiry", bulk_manufacture_date: "delivery.bulk",
  location: "delivery.location", reference: "delivery.reference",
};

const fmt = (n: number | null) => (n === null ? "" : new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 }).format(n));

function explain(e: unknown, tr: Explain): string {
  if (e instanceof ApiError) {
    try {
      const d = JSON.parse(e.detail);
      if (d.code) {
        const key = `import.err.${d.code}`;
        const text = tr(key) === key ? tr(`delivery.err.${d.code}`) : tr(key);
        return d.row_no ? `${tr("import.rowErr")} ${d.row_no}: ${text}` : text;
      }
    } catch {
      /* kein JSON */
    }
  }
  return (e as Error).message;
}

async function failure(res: Response, tr: Explain): Promise<{ text: string; importId?: number }> {
  try {
    const d = (await res.json()).detail;
    if (d?.code) {
      const key = `import.err.${d.code}`;
      return { text: d.code === "duplicate_file" ? tr("import.duplicateFile") : tr(key), importId: d.import_id };
    }
    return { text: String(d ?? res.statusText) };
  } catch {
    return { text: res.statusText };
  }
}

// --- Formular erzeugen, Datei hochladen, Importliste ------------------------------------------------------


export function ImportPanel() {
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const canBook = useCan("RM-33");
  const orders = useFetch<OrderListItem[]>("/orders?status=form_sent");
  const [onlyOpen, setOnlyOpen] = useState(true);
  const imports = useFetch<ImportSummary[]>(`/delivery-imports?open_only=${onlyOpen}`);
  const [selected, setSelected] = useState<number[]>([]);
  const [message, setMessage] = useState<{ text: string; importId?: number } | null>(null);
  const withOpen = (orders.data ?? []).filter((o) => o.open_lines > 0);

  async function download() {
    setMessage(null);
    const res = await fetch("/api/delivery-forms", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ order_ids: selected }),
    });
    if (!res.ok) return setMessage(await failure(res, tr));
    const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "Lieferformular.xlsx";
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function upload(file: File) {
    setMessage(null);
    const res = await fetch(`/api/delivery-imports?filename=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    if (!res.ok) return setMessage(await failure(res, tr));
    nav(`/deliveries/imports/${((await res.json()) as ImportDetail).id}`);
  }

  if (!canBook) return null;
  return (
    <>
      <section className="card">
        <h2>{t("import.formTitle")}</h2>
        <p className="muted">{t("import.formHelp")}</p>
        {withOpen.length === 0 ? (
          <p className="muted">{t("import.noOrders")}</p>
        ) : (
          <>
            <p className="muted">{t("import.selectOrders")}</p>
            <div className="toolbar">
              {withOpen.map((o) => (
                <label key={o.id} className="check">
                  <input
                    type="checkbox" checked={selected.includes(o.id)}
                    onChange={(e) => setSelected(e.target.checked ? [...selected, o.id] : selected.filter((x) => x !== o.id))}
                  />
                  {" "}{o.order_no} ({o.studies.join(", ")}, {o.open_lines})
                </label>
              ))}
            </div>
            <button onClick={download}>{t("import.download")}</button>
          </>
        )}
      </section>

      <section className="card">
        <h2>{t("import.uploadTitle")}</h2>
        <input
          type="file" accept=".xlsx" aria-label={t("import.upload")}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) void upload(file);
          }}
        />
        {message && (
          <p className="error">
            {message.text} {message.importId && <Link to={`/deliveries/imports/${message.importId}`}>{t("import.openExisting")}</Link>}
          </p>
        )}
      </section>

      <h2>{t("import.listTitle")}</h2>
      <p>
        <label className="check">
          <input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} /> {t("import.onlyOpen")}
        </label>
      </p>
      <table>
        <thead>
          <tr>
            <th>{t("import.file")}</th>
            <th>{t("import.form")}</th>
            <th>{t("import.uploadedBy")}</th>
            <th>{t("import.uploadedAt")}</th>
            <th className="num">{t("import.rows")}</th>
            <th className="num">{t("import.openRows")}</th>
            <th className="num">{t("import.bookedRows")}</th>
            <th className="num">{t("import.ignoredRows")}</th>
          </tr>
        </thead>
        <tbody>
          {(imports.data ?? []).map((i) => (
            <tr key={i.id} className="clickable" onClick={() => nav(`/deliveries/imports/${i.id}`)}>
              <td>{i.filename}</td>
              <td>{i.form_no}</td>
              <td>{i.uploaded_by}</td>
              <td>{new Date(i.uploaded_at).toLocaleString()}</td>
              <td className="num">{i.rows}</td>
              <td className="num">{i.open_rows}</td>
              <td className="num">{i.booked_rows}</td>
              <td className="num">{i.ignored_rows}</td>
            </tr>
          ))}
          {imports.data?.length === 0 && (
            <tr>
              <td colSpan={8}>{t("common.none")}</td>
            </tr>
          )}
        </tbody>
      </table>
    </>
  );
}

// --- UF: Zeilen ergänzen und zuordnen ------------------------------------------------------------------------


function RowCard(props: { imp: ImportDetail; row: ImportRow; selected: boolean; onSelect: (on: boolean) => void; onChange: (r: ImportRow) => void; fail: (e: unknown) => void }) {
  const { row, imp } = props;
  const { t, tr } = useI18n();
  const canEnter = useCan("RM-33");
  const canConfirm = useCan("RM-35");
  const [data, setData] = useState(row.data);
  const [alloc, setAlloc] = useState<Record<number, string>>(
    Object.fromEntries(row.candidates.filter((c) => c.allocated !== null).map((c) => [c.order_line_id, String(c.allocated)])),
  );
  const open = row.status === "open";
  const unit = data.unit;
  const failing = new Set(row.issues.map((i) => i.field));
  const patch = (body: unknown) =>
    send<ImportRow>("PATCH", `/delivery-imports/${imp.id}/rows/${row.id}`, body).then(props.onChange).catch(props.fail);
  const dirty = JSON.stringify(data) !== JSON.stringify(row.data);

  const input = (key: keyof ImportRow["data"], label: string) => {
    const isDate = DATE_FIELDS.has(key);
    const asDate = isDate && /^(\d{4}-\d{2}-\d{2})?$/.test(data[key]);
    return (
      <label key={key} className={failing.has(key) ? "error" : undefined}>
        {label}
        {key === "unit" && row.article ? (
          <select disabled={!open || !canEnter} value={data.unit} onChange={(e) => setData({ ...data, unit: e.target.value })}>
            <option value="" />
            {row.article.units.map((u) => <option key={u} value={u}>{u}</option>)}
          </select>
        ) : (
          <input
            type={asDate ? "date" : "text"} disabled={!open || !canEnter} value={data[key]}
            onChange={(e) => setData({ ...data, [key]: e.target.value })}
          />
        )}
      </label>
    );
  };

  return (
    <section className="card">
      <h2>
        {open && (
          <input type="checkbox" checked={props.selected} disabled={!row.ready} onChange={(e) => props.onSelect(e.target.checked)} />
        )}{" "}
        {t("import.row")} {row.row_no}{" "}
        <small>
          {row.position
            ? `${t("import.position")} ${row.position.pos_no}: ${row.position.order_no} · ${row.position.study_code} · ${row.position.plan_lot} · ${row.position.device_type}`
            : t("import.noPosition")}
          {" · "}
          {row.status !== "open" ? tr(`import.status.${row.status}`) : row.ready ? t("import.ready") : t("import.incomplete")}
          {row.delivery_no && <> · {t("import.bookedAs")} {row.delivery_no}</>}
        </small>
      </h2>
      <p>{row.article ? `${row.article.article_no} – ${row.article.name}` : ""}</p>

      <div className="form">
        {!row.position && (
          <label className={failing.has("article_no") ? "error" : undefined}>
            {t("material.article")}
            <input disabled={!open || !canEnter} value={data.article_no} onChange={(e) => setData({ ...data, article_no: e.target.value })} />
          </label>
        )}
        {FIELDS.filter((f) => f.key !== "lot_ua" || row.article?.dual_lot || data.lot_ua).map((f) => input(f.key, t(f.label)))}
      </div>
      {open && canEnter && (
        <p className="toolbar">
          <button disabled={!dirty} onClick={() => patch({ data })}>{t("import.save")}</button>
          <button onClick={() => patch({ ignore: true })}>{t("import.ignore")}</button>
        </p>
      )}
      {row.status === "ignored" && canEnter && <p><button onClick={() => patch({ ignore: false })}>{t("import.reopen")}</button></p>}

      {open && row.issues.length > 0 && (
        <ul className="error">
          {row.issues.map((i, n) => <li key={n}>{tr(`import.issue.${i.code}`)}</li>)}
        </ul>
      )}

      {open && row.candidates.length > 0 && row.article && (
        <>
          <h3>{t("import.alloc")}</h3>
          {row.needs_confirmation && !row.confirmed && <p className="warn">{t("import.needsConfirm")}</p>}
          <table>
            <thead>
              <tr>
                <th>{t("orders.no")}</th>
                <th>{t("studies.code")}</th>
                <th>{t("orders.lot")}</th>
                <th>{t("material.device")}</th>
                <th>{t("orders.neededBy")}</th>
                <th className="num">{t("delivery.open")}</th>
                <th>{t("delivery.quantity")}</th>
              </tr>
            </thead>
            <tbody>
              {row.candidates.map((c) => (
                <tr key={c.order_line_id}>
                  <td>{c.order_no}</td>
                  <td>{c.study_code}</td>
                  <td>{c.plan_lot}{c.bound_lot && <small> ({t("delivery.boundLot")}: {c.bound_lot})</small>}</td>
                  <td>{c.device_type}</td>
                  <td>{c.needed_by}</td>
                  <td className="num">{fmt(c.open_quantity)} {unit}</td>
                  <td>
                    <input
                      type="number" min={0} step="any" className="narrow" disabled={!canConfirm}
                      value={alloc[c.order_line_id] ?? ""}
                      onChange={(e) => setAlloc({ ...alloc, [c.order_line_id]: e.target.value })}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            {t("import.surplus")}: {fmt(row.surplus)} {unit}
            {row.confirmed && <> · {t("import.confirmedBy")} {row.confirmed_by}</>}
          </p>
          {canConfirm ? (
            <button
              disabled={dirty}
              onClick={() =>
                patch({
                  allocations: Object.entries(alloc).filter(([, q]) => Number(q) > 0).map(([id, q]) => ({ order_line_id: Number(id), quantity: Number(q) })),
                })
              }
            >
              {t("import.confirm")}
            </button>
          ) : (
            row.needs_confirmation && <p className="muted">{t("import.noConfirmRight")}</p>
          )}
        </>
      )}

      <details>
        <summary>{t("import.source")}</summary>
        <ul>
          {Object.entries(row.source)
            .filter(([k, v]) => v && SOURCE_LABELS[k])
            .map(([k, v]) => <li key={k}>{t(SOURCE_LABELS[k])}: {v}</li>)}
        </ul>
      </details>
    </section>
  );
}

export function DeliveryImportPage() {
  const { id } = useParams();
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const canBook = useCan("RM-33");
  const { data, error, reload } = useFetch<ImportDetail>(`/delivery-imports/${id}`);
  const [selected, setSelected] = useState<number[]>([]);
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const [rows, setRows] = useState<ImportRow[]>([]);

  useEffect(() => {
    if (data) setRows(data.items);
  }, [data]);

  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>{t("common.loading")}</p>;

  const fail = (e: unknown) => setMessage({ text: explain(e, tr), ok: false });
  const changed = (r: ImportRow) => {
    setMessage(null);
    setRows(rows.map((x) => (x.id === r.id ? r : x)));
    if (!r.ready) setSelected(selected.filter((s) => s !== r.id));
  };
  const book = (row_ids: number[] | null) =>
    send<ImportDetail>("POST", `/delivery-imports/${data.id}/book`, { row_ids })
      .then((r) => {
        setMessage({ text: `${t("import.bookedDone")} ${(r.deliveries ?? []).map((d) => d.delivery_no).join(", ")}`, ok: true });
        setSelected([]);
        reload();
      })
      .catch(fail);
  const ready = rows.filter((r) => r.ready);

  return (
    <>
      <p><button onClick={() => nav("/deliveries")}>{t("common.back")}</button></p>
      <h1>
        {t("import.title")} <small>{data.filename}{data.form_no && ` · ${data.form_no}`} · {data.uploaded_by}</small>
      </h1>
      <p>
        {t("import.openRows")}: {rows.filter((r) => r.status === "open").length} · {t("import.bookedRows")}: {rows.filter((r) => r.status === "booked").length} ·{" "}
        {t("import.ignoredRows")}: {rows.filter((r) => r.status === "ignored").length}
      </p>
      {message && <p className={message.ok ? undefined : "error"}>{message.text}</p>}
      {canBook && (
        <p className="toolbar">
          <button disabled={selected.length === 0} onClick={() => book(selected)}>{t("import.bookSelected")}</button>
          <button disabled={ready.length === 0} onClick={() => book(null)}>{t("import.bookReady")} ({ready.length})</button>
        </p>
      )}
      {rows.map((r) => (
        <RowCard
          key={`${r.id}-${r.status}-${r.confirmed}-${JSON.stringify(r.data)}-${r.candidates.map((c) => c.allocated).join(",")}`}
          imp={data} row={r} selected={selected.includes(r.id)} fail={fail} onChange={changed}
          onSelect={(on) => setSelected(on ? [...selected, r.id] : selected.filter((s) => s !== r.id))}
        />
      ))}
    </>
  );
}
