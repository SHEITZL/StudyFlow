import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, send, type Assay, type ResultImportDetail, type ResultImportSummary, type ResultMapping, type ResultRow, type StudyOption } from "../api";
import { useCan } from "../auth";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

const DETERMINATIONS = ["sample", "positive_control", "negative_control", "calibrator", "curve_control"];
const fmt = (n: number) => new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 }).format(n);

function useExplain() {
  const { tr } = useI18n();
  return (e: unknown): string => {
    if (e instanceof ApiError) {
      try {
        const d = JSON.parse(e.detail);
        if (d.code) {
          const own = `result.err.${d.code}`;
          const text = tr(own) !== own ? tr(own) : tr(`delivery.err.${d.code}`);
          return d.lot && d.missing ? `${text} (${d.article_no}, ${d.lot}: ${d.missing})` : text;
        }
      } catch {
        /* kein JSON */
      }
    }
    return (e as Error).message;
  };
}

// --- Übersicht und Upload ---------------------------------------------------------------------------------


export function ResultImportsPage() {
  const { t } = useI18n();
  const nav = useNavigate();
  const explain = useExplain();
  const canUpload = useCan("RM-41");
  const canProfile = useCan("RM-18");
  const [onlyOpen, setOnlyOpen] = useState(true);
  const imports = useFetch<ResultImportSummary[]>(`/result-imports?open_only=${onlyOpen}`);
  const options = useFetch<StudyOption[]>(canUpload ? "/result-imports/study-options" : null);
  const mappings = useFetch<ResultMapping[]>("/result-mappings");
  const [studyId, setStudyId] = useState("");
  const [error, setError] = useState<{ text: string; importId?: number } | null>(null);

  async function upload(file: File) {
    setError(null);
    const res = await fetch(`/api/result-imports?study_id=${studyId}&filename=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    if (res.ok) return nav(`/results/${((await res.json()) as ResultImportDetail).id}`);
    let detail = res.statusText;
    try {
      detail = JSON.stringify((await res.json()).detail);
    } catch {
      /* Antwort ohne JSON */
    }
    const err = new ApiError(res.status, detail);
    let importId: number | undefined;
    try {
      importId = JSON.parse(detail).import_id;
    } catch {
      /* kein JSON */
    }
    setError({ text: explain(err), importId });
  }

  return (
    <>
      <h1>{t("result.title")}</h1>
      <p className="muted">{t("result.help")}</p>
      {canUpload && (
        <section className="card form">
          <label>
            {t("result.study")}
            <select value={studyId} onChange={(e) => setStudyId(e.target.value)}>
              <option value="">{t("result.chooseStudy")}</option>
              {(options.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}
            </select>
          </label>
          <label>
            {t("result.upload")}
            <input
              type="file" disabled={!studyId}
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (f) void upload(f);
              }}
            />
          </label>
          {error && (
            <p className="error wide">
              {error.text} {error.importId && <Link to={`/results/${error.importId}`}>{t("result.openExisting")}</Link>}
            </p>
          )}
        </section>
      )}

      <p>
        <label className="check">
          <input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} /> {t("result.onlyOpen")}
        </label>
      </p>
      <table>
        <thead>
          <tr>
            <th>{t("result.file")}</th>
            <th>{t("result.study")}</th>
            <th>{t("result.uploadedBy")}</th>
            <th>{t("result.uploadedAt")}</th>
            <th className="num">{t("result.rows")}</th>
            <th className="num">{t("result.open")}</th>
            <th className="num">{t("result.booked")}</th>
            <th className="num">{t("result.ignored")}</th>
          </tr>
        </thead>
        <tbody>
          {(imports.data ?? []).map((i) => (
            <tr key={i.id} className="clickable" onClick={() => nav(`/results/${i.id}`)}>
              <td>{i.filename}</td>
              <td>{i.study_code}</td>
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

      {(mappings.data?.length ?? 0) > 0 && (
        <>
          <h2>{t("result.profile")}</h2>
          <table>
            <tbody>
              {mappings.data!.map((m) => (
                <tr key={m.id}>
                  <td>{m.kind === "test" ? t("result.testCode") : t("result.typeCode")}</td>
                  <td>{m.code}</td>
                  <td>{m.value}</td>
                  <td>
                    {canProfile && (
                      <button onClick={() => send("DELETE", `/result-mappings/${m.id}`).then(mappings.reload)}>{t("result.profileDelete")}</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}

// --- UF: Zuordnung, Prüfung und Buchung ----------------------------------------------------------------------


function Resolve({ label, code, count, options, onApply, canRemember }: {
  label: string; code: string; count: number; options: { value: string; label: string }[];
  onApply: (value: string, remember: boolean) => void; canRemember: boolean;
}) {
  const { t } = useI18n();
  const [value, setValue] = useState("");
  const [remember, setRemember] = useState(false);
  return (
    <tr>
      <td>{label}</td>
      <td>{code || "–"}</td>
      <td className="num">{count}</td>
      <td>
        <select value={value} onChange={(e) => setValue(e.target.value)}>
          <option value="" />
          {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </td>
      <td>
        {canRemember && (
          <label className="check">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> {t("result.remember")}
          </label>
        )}
      </td>
      <td><button disabled={!value} onClick={() => onApply(value, remember)}>{t("result.apply")}</button></td>
    </tr>
  );
}

export function ResultImportPage() {
  const { id } = useParams();
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const explain = useExplain();
  const canUpload = useCan("RM-41");
  const canReverse = useCan("RM-43");
  const canProfile = useCan("RM-18");
  const { data, error, reload } = useFetch<ResultImportDetail>(`/result-imports/${id}`);
  const assays = useFetch<Assay[]>("/assays");
  const options = useFetch<StudyOption[]>(canUpload ? "/result-imports/study-options" : null);
  const [detail, setDetail] = useState<ResultImportDetail | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [ignoring, setIgnoring] = useState(false);
  const [target, setTarget] = useState({ study: "", run: "" });
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const current = detail ?? data;
  if (error) return <p className="error">{error}</p>;
  if (!current) return <p>{t("common.loading")}</p>;

  const studies = new Map<number, StudyOption>([...current.studies, ...(options.data ?? [])].map((s) => [s.id, s]));
  const targetStudy = target.study ? studies.get(Number(target.study)) : undefined;

  const run = async <T extends ResultImportDetail>(call: () => Promise<T>, ok?: (r: T) => string) => {
    setMessage(null);
    try {
      const r = await call();
      setDetail(r);
      if (ok) setMessage({ text: ok(r), ok: true });
    } catch (e) {
      setMessage({ text: explain(e), ok: false });
    }
  };
  const path = `/result-imports/${current.id}`;
  const apply = (kind: string, code: string, value: string, remember: boolean) =>
    run(() => send<ResultImportDetail>("PUT", `${path}/overrides`, { kind, code, value, remember }));
  const assign = (body: Record<string, unknown>) => run(() => send<ResultImportDetail>("PATCH", `${path}/rows`, body));
  const book = (ids: number[] | null) =>
    run(
      () => send<ResultImportDetail>("POST", `${path}/book`, { row_ids: ids }).then((r) => { setSelected([]); return r; }),
      (r) => `${t("result.bookedDone")} ${r.movements} ${t("result.movements")}`,
    );
  const reverse = (row: ResultRow) => {
    const reason = window.prompt(t("result.reverseReason"));
    if (reason) void run(() => send<ResultImportDetail>("POST", `${path}/rows/${row.id}/reverse`, { reason }));
  };
  const openRows = current.rows.filter((r) => r.status === "open");
  const selectedIds = new Set(selected);
  const selectedOpen = openRows.filter((r) => selectedIds.has(r.id));
  const selectedIgnored = current.rows.filter((r) => r.status === "ignored" && selectedIds.has(r.id));
  const allOpenSelected = openRows.length > 0 && selectedOpen.length === openRows.length;
  const someOpenSelected = selectedOpen.length > 0 && !allOpenSelected;
  const toggle = (rowId: number, on: boolean) =>
    setSelected((previous) => on ? [...previous, rowId] : previous.filter((x) => x !== rowId));
  const toggleAllOpen = (checked: boolean) => {
    if (checked) setSelected(openRows.map((r) => r.id));
    else {
      const openIds = new Set(openRows.map((r) => r.id));
      setSelected((previous) => previous.filter((id) => !openIds.has(id)));
    }
  };
  const ignoreSelected = async () => {
    if (ignoring || selectedOpen.length === 0) return;
    setIgnoring(true);
    try {
      await run(async () => {
        const updated = await send<ResultImportDetail>("PATCH", `${path}/rows`, {
          row_ids: selectedOpen.map((r) => r.id), ignore: true,
        });
        setSelected([]);
        return updated;
      });
    } finally {
      setIgnoring(false);
    }
  };
  const u = current.unresolved;
  const hasUnresolved = u.test.length + u.type.length + u.lot.length > 0;
  const ignoreLabel = selectedOpen.length === 0 ? t("result.ignore")
    : selectedOpen.length === 1 ? t("result.ignoreOne")
      : t("result.ignoreMultiple").replace("{count}", String(selectedOpen.length));

  return (
    <>
      <p><button onClick={() => nav("/results")}>{t("common.back")}</button></p>
      <h1>{current.filename} <small>{current.study_code} · {current.uploaded_by}</small></h1>
      <p className="muted">
        {t("result.meta")}: {current.meta.InstrName} · ID {current.meta.InstrID} · {current.meta.InstrSerialNo} · {current.meta["Start Time"]} – {current.meta["End Time"]}
      </p>
      <p>
        {t("result.counts")}: {current.counts.rows} ({Object.entries(current.counts.by_type).map(([k, n]) => `${k} ${n}`).join(", ")}) ·{" "}
        {t("result.open")}: {current.counts.open} · {t("result.ready")}: {current.counts.ready} · {t("result.booked")}: {current.counts.booked} ·{" "}
        {t("result.ignored")}: {current.counts.ignored}
      </p>
      {message && <p className={message.ok ? undefined : "error"}>{message.text}</p>}

      {hasUnresolved && canUpload && (
        <section className="card">
          <h2>{t("result.clarify")}</h2>
          <table>
            <tbody>
              {u.test.map((x) => (
                <Resolve key={`t${x.code}`} label={t("result.testCode")} code={x.code} count={x.count} canRemember={canProfile}
                  options={(assays.data ?? []).map((a) => ({ value: a.code, label: a.code }))} onApply={(v, r) => apply("test", x.code, v, r)} />
              ))}
              {u.type.map((x) => (
                <Resolve key={`y${x.code}`} label={t("result.typeCode")} code={x.code} count={x.count} canRemember={canProfile}
                  options={DETERMINATIONS.map((d) => ({ value: d, label: tr(`result.det.${d}`) }))} onApply={(v, r) => apply("type", x.code, v, r)} />
              ))}
              {u.lot.map((x) => (
                <Resolve key={`l${x.article_id}|${x.lot}`} label={`${t("result.lotUnknown")}: ${x.article_no}`} code={x.lot} count={x.count} canRemember={false}
                  options={x.options.map((o) => ({ value: String(o.batch_id), label: o.label }))} onApply={(v) => apply("lot", `${x.article_id}|${x.lot}`, v, false)} />
              ))}
            </tbody>
          </table>
        </section>
      )}

      {current.stock.length > 0 && (
        <section className="card">
          <h2>{t("result.stockCheck")}</h2>
          <table>
            <thead>
              <tr>
                <th>{t("material.article")}</th>
                <th>{t("result.lot")}</th>
                <th>{t("result.study")}</th>
                <th>{t("orders.lot")}</th>
                <th className="num">{t("result.needed")}</th>
                <th className="num">{t("result.assigned")}</th>
                <th className="num">{t("result.autoAssign")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {current.stock.map((s, i) => (
                <tr key={i}>
                  <td>{s.article_no}</td>
                  <td>{s.lot}</td>
                  <td>{s.study_code}</td>
                  <td>{s.plan_lot}</td>
                  <td className="num">{fmt(s.needed)}</td>
                  <td className="num">{fmt(s.assigned)}</td>
                  <td className="num">{fmt(s.auto_assign)}</td>
                  <td className={s.ok ? "muted" : "error"}>{s.ok ? t("result.stockOk") : t("result.stockShort")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {canUpload && (openRows.length > 0 || current.counts.ignored > 0) && (
        <section className="card form">
          {openRows.length > 0 && (
            <>
              <label>
                {t("result.study")}
                <select value={target.study} onChange={(e) => setTarget({ study: e.target.value, run: "" })}>
                  <option value="" />
                  {[...studies.values()].map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}
                </select>
              </label>
              <label>
                {t("result.run")}
                <select value={target.run} onChange={(e) => setTarget({ ...target, run: e.target.value })}>
                  <option value="" />
                  {(targetStudy?.runs ?? []).map((r) => <option key={r.run_id} value={r.run_id}>{r.run_id} · {r.plan_lot} · {r.device_type}</option>)}
                </select>
              </label>
            </>
          )}
          <div className="actions">
            {openRows.length > 0 && (
              <>
                <button
                  disabled={ignoring || (!target.study && !target.run)}
                  onClick={() => assign({ row_ids: selected.length ? selected : null, study_id: target.study ? Number(target.study) : null, run_id: target.run || null })}
                >
                  {t("result.assignTo")}: {selected.length ? `${selected.length} ${t("result.selected")}` : t("result.allOpen")}
                </button>
                <button disabled={ignoring || selectedOpen.length === 0} onClick={ignoreSelected}>{ignoreLabel}</button>
              </>
            )}
            {current.counts.ignored > 0 && (
              <button disabled={ignoring || selectedIgnored.length === 0}
                onClick={() => assign({ row_ids: selectedIgnored.map((r) => r.id), ignore: false })}>{t("result.reopen")}</button>
            )}
          </div>
        </section>
      )}

      {canUpload && openRows.length > 0 && (
        <p className="toolbar">
          <button disabled={ignoring || selected.length === 0} onClick={() => book(selected)}>{t("result.bookSelected")}</button>
          <button disabled={ignoring || current.counts.ready === 0} onClick={() => book(null)}>{t("result.bookReady")} ({current.counts.ready})</button>
          <button disabled={ignoring} onClick={reload}>↻</button>
        </p>
      )}

      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">
                {canUpload && (
                  <input
                    type="checkbox" checked={allOpenSelected} disabled={ignoring || openRows.length === 0}
                    aria-label={t("result.selectAllOpen")} title={t("result.selectAllOpen")}
                    ref={(input) => { if (input) input.indeterminate = someOpenSelected; }}
                    onChange={(e) => toggleAllOpen(e.target.checked)}
                  />
                )}
              </th>
              <th>{t("result.seq")}</th>
              <th>{t("result.time")}</th>
              <th>{t("result.sample")}</th>
              <th>{t("result.test")}</th>
              <th>{t("result.type")}</th>
              <th>{t("result.study")}</th>
              <th>{t("result.run")}</th>
              <th>{t("result.consumption")}</th>
              <th>{t("result.issues")}</th>
              <th>{t("common.status")}</th>
            </tr>
          </thead>
          <tbody>
            {current.rows.map((r) => (
              <tr key={r.id} className={r.status === "open" ? undefined : "muted"}>
                <td>{r.status !== "booked" && <input type="checkbox" checked={selectedIds.has(r.id)} disabled={ignoring} onChange={(e) => toggle(r.id, e.target.checked)} />}</td>
                <td>{r.seq}</td>
                <td>{r.source.MeasTime}</td>
                <td>{r.source.Sample}</td>
                <td>{r.source.Test}</td>
                <td>{r.source.Type}{r.determination && <small> ({tr(`result.det.${r.determination}`)})</small>}</td>
                <td>{r.study_id ? studies.get(r.study_id)?.code ?? "" : ""}</td>
                <td>{r.run_id}</td>
                <td>{r.consumption.map((c) => `${c.article_no} ${fmt(c.amount)} ${c.consumption_unit} (${c.lot})`).join("; ")}</td>
                <td>
                  {r.issues.map((i, n) => <div key={n} className="error">{tr(`result.issue.${i.code}`)}</div>)}
                  {r.flags.map((f) => <div key={f} className="warn">{tr(`result.flag.${f}`)}</div>)}
                </td>
                <td>
                  {tr(`result.status.${r.status}`)}{r.status === "open" && r.ready && <> · {t("result.ready")}</>}
                  {r.status === "booked" && canReverse && <> <button onClick={() => reverse(r)}>{t("result.reverse")}</button></>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
