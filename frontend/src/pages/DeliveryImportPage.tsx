import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, send, type ImportData, type ImportDetail, type ImportRow, type ImportSummary, type OrderListItem } from "../api";
import { useCan } from "../auth";
import { useI18n, type MessageKey } from "../i18n";
import { useFetch } from "../useFetch";

type Explain = (key: string) => string;
type ImportMessage = { text: string; importId?: number };
type Preview = Pick<ImportDetail, "filename" | "form_no" | "items">;
type RowPatch = {
  data?: ImportData;
  allocations?: { order_line_id: number; quantity: number }[];
  ignore?: boolean;
};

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


export function ImportPanel({ onPreview }: { onPreview: (file: File) => void }) {
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const canBook = useCan("RM-33");
  const orders = useFetch<OrderListItem[]>("/orders?status=form_sent");
  const [onlyOpen, setOnlyOpen] = useState(true);
  const imports = useFetch<ImportSummary[]>(`/delivery-imports?open_only=${onlyOpen}`);
  const [selected, setSelected] = useState<number[]>([]);
  const [message, setMessage] = useState<ImportMessage | null>(null);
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
            if (file) onPreview(file);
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


function allocationInputs(row: ImportRow): Record<number, string> {
  return Object.fromEntries(row.candidates.filter((c) => c.allocated !== null).map((c) => [c.order_line_id, String(c.allocated)]));
}

function RowCard(props: {
  row: ImportRow;
  selected?: boolean;
  onSelect?: (on: boolean) => void;
  onPatch: (body: RowPatch) => Promise<ImportRow | undefined>;
  onDirtyChange?: (rowNo: number, dirty: boolean) => void;
}) {
  const { row, onSelect, onDirtyChange } = props;
  const { t, tr } = useI18n();
  const canEnter = useCan("RM-33");
  const canConfirm = useCan("RM-35");
  const [data, setData] = useState(row.data);
  const [alloc, setAlloc] = useState(() => allocationInputs(row));
  const open = row.status === "open";
  const unit = data.unit;
  const failing = new Set(row.issues.map((i) => i.field));
  const patch = async (body: RowPatch) => {
    const updated = await props.onPatch(body);
    if (updated) {
      setData(updated.data);
      setAlloc(allocationInputs(updated));
    }
  };
  const dirty = JSON.stringify(data) !== JSON.stringify(row.data);
  const unsaved = open && (dirty || JSON.stringify(alloc) !== JSON.stringify(allocationInputs(row)));
  useEffect(() => {
    onDirtyChange?.(row.row_no, unsaved);
  }, [onDirtyChange, row.row_no, unsaved]);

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
        {open && onSelect && (
          <input type="checkbox" checked={props.selected} disabled={!row.ready} onChange={(e) => onSelect(e.target.checked)} />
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
          <button disabled={!dirty} onClick={() => patch({ data })}>{t(onDirtyChange ? "import.checkPreviewRow" : "import.save")}</button>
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

function readWorkbook(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
    reader.onerror = () => reject(new ApiError(400, '{"code":"file_invalid"}'));
    reader.readAsDataURL(file);
  });
}

function previewMessage(error: unknown, tr: Explain): ImportMessage {
  if (error instanceof ApiError && error.status === 409) {
    try {
      const { code, import_id } = JSON.parse(error.detail);
      if (code === "duplicate_file") return { text: tr("import.duplicateFile"), importId: import_id };
    } catch {
      // Other server errors use the regular error message.
    }
  }
  return { text: explain(error, tr) };
}

export function DeliveryImportPreview({ file, onCancel }: { file: File; onCancel: () => void }) {
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const [content, setContent] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [changes, setChanges] = useState<Record<number, RowPatch>>({});
  const [dirtyRows, setDirtyRows] = useState<Set<number>>(() => new Set());
  const [pending, setPending] = useState<"row" | "confirm" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const onDirtyChange = useCallback((rowNo: number, dirty: boolean) => {
    setDirtyRows((current) => {
      if (current.has(rowNo) === dirty) return current;
      const next = new Set(current);
      if (dirty) next.add(rowNo);
      else next.delete(rowNo);
      return next;
    });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        if (file.size > 5_000_000) throw new ApiError(413, '{"code":"file_invalid"}');
        const encoded = await readWorkbook(file);
        if (controller.signal.aborted) return;
        const data = await api<Preview>("/delivery-imports/preview", {
          method: "POST", body: JSON.stringify({ filename: file.name, content: encoded }), signal: controller.signal,
        });
        setContent(encoded);
        setPreview(data);
      } catch (e) {
        if (!controller.signal.aborted) setError(e);
      }
    }
    void load();
    return () => controller.abort();
  }, [file]);

  async function checkRow(row: ImportRow, patch: RowPatch): Promise<ImportRow | undefined> {
    const saved = changes[row.row_no];
    const edited = { ...saved, ...patch };
    const data = patch.data;
    if (data && (["article_no", "quantity", "unit"] as const).some((field) => data[field] !== row.data[field])) {
      delete edited.allocations;
    }
    setPending("row");
    setError(null);
    try {
      const data = await send<Preview>("POST", `/delivery-imports/preview?row_no=${row.row_no}`, {
        filename: file.name, content, changes: { [row.row_no]: edited },
      });
      const updated = data.items[0];
      setChanges((current) => ({ ...current, [row.row_no]: edited }));
      setPreview((current) => current && { ...current, items: current.items.map((item) => item.id === row.id ? updated : item) });
      return updated;
    } catch (e) {
      setError(e);
    } finally {
      setPending(null);
    }
  }

  async function confirmImport() {
    setPending("confirm");
    setError(null);
    try {
      const imported = await send<ImportDetail>("POST", "/delivery-imports/confirm", { filename: file.name, content, changes });
      nav(`/deliveries/imports/${imported.id}`);
    } catch (e) {
      setError(e);
      setPending(null);
    }
  }

  const message = error === null ? null : previewMessage(error, tr);
  return (
    <>
      <h1>{t("import.previewTitle")} <small>{file.name}{preview?.form_no && ` · ${preview.form_no}`}</small></h1>
      <p>{t("import.previewHelp")}</p>
      <div className="toolbar">
        <button disabled={pending === "confirm"} onClick={onCancel}>{t("common.cancel")}</button>
        <button disabled={!preview || !!pending || dirtyRows.size > 0} onClick={confirmImport}>{t("import.acceptPreview")}</button>
      </div>
      {dirtyRows.size > 0 && <p className="muted">{t("import.previewUnsaved")}</p>}
      {((!preview && !message) || pending) && <p role="status">{t("common.loading")}</p>}
      {message && (
        <p role="alert" className="error">
          {message.text} {message.importId && <Link to={`/deliveries/imports/${message.importId}`}>{t("import.openExisting")}</Link>}
        </p>
      )}
      <fieldset className="import-preview-rows" disabled={!!pending}>
        {preview?.items.map((row) => (
          <RowCard key={row.id} row={row} onPatch={(patch) => checkRow(row, patch)} onDirtyChange={onDirtyChange} />
        ))}
      </fieldset>
    </>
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
    setRows((current) => current.map((x) => (x.id === r.id ? r : x)));
    if (!r.ready) setSelected((current) => current.filter((s) => s !== r.id));
    return r;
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
          row={r} selected={selected.includes(r.id)}
          onPatch={(body) => send<ImportRow>("PATCH", `/delivery-imports/${data.id}/rows/${r.id}`, body)
            .then(changed).catch((e) => { fail(e); return undefined; })}
          onSelect={(on) => setSelected(on ? [...selected, r.id] : selected.filter((s) => s !== r.id))}
        />
      ))}
    </>
  );
}
