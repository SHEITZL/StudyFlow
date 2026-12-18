import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useCan, usePrivileged } from "../auth";
import {
  send,
  type Assay,
  type DeviceType,
  type Group,
  type Issue,
  type Material,
  type Run,
  type RunNumberField,
  type RunTextField,
  type StatusEvent,
  type Study,
  type TemplateParam,
  type Totals,
  type VersionEntry,
} from "../api";
import { useI18n } from "../i18n";
import HelpColumnHeader from "../components/HelpColumnHeader";
import StudySection from "../components/StudySection";
import { useFetch } from "../useFetch";
import DemandPanel from "./DemandPanel";
import CoveragePanel from "./CoveragePanel";
import MaterialsSection from "./MaterialsSection";
import StudyStockReservations from "./StudyStockReservations";

const TEXT_FIELDS: RunTextField[] = ["run_id", "block_id", "plan_lot", "timepoint", "condition", "instrument", "device_type"];
const NUMBER_FIELDS: RunNumberField[] = [
  "samples", "sample_replicates", "pos_controls", "pos_replicates", "neg_controls", "neg_replicates",
  "calib_curves", "calib_points", "calib_replicates", "curve_controls", "cc_replicates",
];
const TOTAL_ROWS: (keyof Totals)[] = ["samples", "positive_controls", "negative_controls", "calibrator", "curve_controls", "total"];

type Section = "data" | "design" | "material" | "checks" | "history";
type Phase = "draft" | "active" | "done";
const DEFAULT_SECTIONS: Record<Phase, Section[]> = {
  draft: ["data", "design"],
  active: ["material"],
  done: ["history"],
};

/** Nächste freie Run-ID der Form R<n>. */
function nextRunId(runs: Run[]): string {
  const used = runs.map((r) => /^R(\d+)$/.exec(r.run_id)).filter(Boolean).map((m) => Number(m![1]));
  return `R${Math.max(runs.length, ...used) + 1}`;
}

interface Form {
  assay_id: number | null;
  group_id: number | null;
  owner: string;
  planned_start: string;
  comment: string;
  parameters: Study["parameters"];
  runs: Run[];
  materials: Material[];
  reason: string;
}

function toForm(s: Study): Form {
  return {
    assay_id: s.assay_id,
    group_id: s.group_id,
    owner: s.owner,
    planned_start: s.planned_start ?? "",
    comment: s.comment,
    parameters: { ...s.parameters },
    runs: s.runs.map((r) => ({ ...r })),
    materials: s.materials.map((m) => ({ ...m })),
    reason: "",
  };
}

function ParamInput({ p, value, disabled, onChange }: {
  p: TemplateParam;
  value: string | number | boolean | null | undefined;
  disabled: boolean;
  onChange: (v: string | number | boolean | null) => void;
}) {
  const { tr } = useI18n();
  if (p.datatype === "bool") {
    return <input type="checkbox" disabled={disabled} checked={value === true} onChange={(e) => onChange(e.target.checked)} />;
  }
  if (p.datatype === "choice") {
    return (
      <select disabled={disabled} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value || null)}>
        <option value="" />
        {p.choices?.map((c) => (
          <option key={c} value={c}>{tr(`choice.${c}`)}</option>
        ))}
      </select>
    );
  }
  const numeric = p.datatype === "int" || p.datatype === "decimal";
  return (
    <input
      type={numeric ? "number" : p.datatype === "date" ? "date" : "text"}
      step={p.datatype === "decimal" ? "any" : undefined}
      disabled={disabled}
      value={(value as string | number | null) ?? ""}
      onChange={(e) => onChange(e.target.value === "" ? null : numeric ? Number(e.target.value) : e.target.value)}
    />
  );
}

export default function StudyPage() {
  const { id } = useParams();
  return <StudyDetail key={id} id={id!} />;
}

function StudyDetail({ id }: { id: string }) {
  const { t, tr } = useI18n();
  const privileged = usePrivileged();
  const canReserve = useCan("RM-38");
  const nav = useNavigate();
  const { data: study, error, reload } = useFetch<Study>(`/studies/${id}`);
  const assays = useFetch<Assay[]>("/assays");
  const groups = useFetch<Group[]>("/groups");
  const deviceTypes = useFetch<DeviceType[]>("/device-types");
  const [form, setForm] = useState<Form | null>(null);
  const [dirty, setDirty] = useState(false);
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const [sectionOverrides, setSectionOverrides] = useState<Partial<Record<Phase, Partial<Record<Section, boolean>>>>>({});
  const header = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (study) {
      setForm(toForm(study));
      setDirty(false);
    }
  }, [study]);

  const phase: Phase = study?.status === "draft" || study?.status === "done" ? study.status : "active";
  const sectionOpen = (section: Section) => sectionOverrides[phase]?.[section] ?? DEFAULT_SECTIONS[phase].includes(section);
  const setSection = (section: Section, open: boolean) => {
    setSectionOverrides((current) => ({ ...current, [phase]: { ...current[phase], [section]: open } }));
  };
  const sectionProps = (section: Section) => ({
    id: `study-section-${section}`,
    open: sectionOpen(section),
    onToggle: () => setSection(section, !sectionOpen(section)),
  });

  const showHistory = sectionOpen("history");
  const historyQuery = `?v=${study?.version}&status=${study?.status}`;
  const versions = useFetch<VersionEntry[]>(showHistory && study?.actions.can_view_versions ? `/studies/${id}/versions${historyQuery}` : null);
  const history = useFetch<StatusEvent[]>(showHistory ? `/studies/${id}/status-history${historyQuery}` : null);

  if (error) return <p className="error">{error}</p>;
  if (!study || !form) return <p>{t("common.loading")}</p>;

  const readOnly = !study.actions.can_edit;
  const beforeStart = phase === "active" && study.status !== "running";
  const startBlocked = beforeStart && !study.readiness.ready;
  const closingBlockers = study.closing_blockers ?? [];
  const issueCount = study.issues.length + Number(startBlocked) + closingBlockers.length;
  const checksSummary = [
    issueCount > 0 ? `${issueCount} ${t(issueCount === 1 ? "study.group.issue" : "study.group.issues")}` : "",
    study.warnings.length > 0 ? `${study.warnings.length} ${t(study.warnings.length === 1 ? "study.group.warning" : "study.group.warnings")}` : "",
  ].filter(Boolean).join(" · ");

  const jumpToSection = (section: Section) => {
    setSection(section, true);
    const target = document.getElementById(`${sectionProps(section).id}-toggle`);
    if (target) {
      target.focus({ preventScroll: true });
      window.scrollTo({ top: window.scrollY + target.getBoundingClientRect().top - (header.current?.offsetHeight ?? 0) - 12 });
    }
  };
  const edit = (patch: Partial<Form>) => {
    setForm({ ...form, ...patch });
    setDirty(true);
  };
  const editRun = (i: number, patch: Partial<Run>) =>
    edit({ runs: form.runs.map((r, j) => (j === i ? { ...r, ...patch } : r)) });

  async function act(fn: () => Promise<unknown>, okText?: string) {
    setMessage(null);
    try {
      await fn();
      if (okText) setMessage({ text: okText, ok: true });
      reload();
    } catch (e) {
      setMessage({ text: (e as Error).message, ok: false });
    }
  }

  const save = () =>
    act(
      () =>
        send("PUT", `/studies/${study.id}`, {
          assay_id: form.assay_id,
          group_id: form.group_id,
          owner: form.owner,
          planned_start: form.planned_start || null,
          comment: form.comment,
          parameters: form.parameters,
          runs: form.runs.map(({ ...r }) => r),
          materials: form.materials.map(({ article_no: _no, article_name: _name, ...m }) => m),
          reason: form.reason,
        }),
      t("study.saved"),
    );

  const changeStatus = (to: string, reasonRequired: boolean) => {
    let reason = "";
    if (reasonRequired) {
      reason = (window.prompt(t("study.reasonPrompt")) ?? "").trim();
      if (!reason) return;
    }
    if (!window.confirm(t("study.confirmStatus"))) return;
    act(() => send("POST", `/studies/${study.id}/status`, { to, confirm: true, reason }));
  };

  const reopen = () => {
    const reason = (window.prompt(t("study.reasonPrompt")) ?? "").trim();
    if (!reason || !window.confirm(t("study.confirmStatus"))) return;
    act(() => send("POST", `/studies/${study.id}/reopen`, { confirm: true, reason }));
  };

  const transitionLabel = (to: string, reasonRequired: boolean) => {
    if (to === "draft") return t("study.reopen");
    if (to === "design_done") return t("study.closeDesign");
    if (to === "running") return t("study.start");
    if (to === "done") return reasonRequired ? t("study.finishEarly") : t("study.finish");
    return tr(`status.${to}`);
  };

  const copy = () => {
    let code = "";
    if (privileged) {
      const input = window.prompt(t("study.copyCode"), "");
      if (input === null) return;
      code = input.trim();
    } else if (!window.confirm(t("study.copyConfirm"))) return;
    act(async () => {
      const created = await send<{ id: number }>("POST", `/studies/${study.id}/copy`, { code });
      nav(`/studies/${created.id}`);
    });
  };

  const remove = () => {
    if (!window.confirm(t("study.confirmDelete"))) return;
    act(async () => {
      await send("DELETE", `/studies/${study.id}`);
      nav("/");
    });
  };

  const addRun = () => {
    const last = form.runs[form.runs.length - 1];
    const blank = Object.fromEntries(NUMBER_FIELDS.map((f) => [f, null])) as Record<RunNumberField, number | null>;
    const texts = Object.fromEntries(TEXT_FIELDS.map((f) => [f, ""])) as Record<RunTextField, string>;
    edit({
      runs: [
        ...form.runs,
        {
          ...blank, ...study.template.run_defaults, ...texts,
          run_id: nextRunId(form.runs), plan_lot: last?.plan_lot ?? "Lot 1", device_type: last?.device_type ?? "",
        },
      ],
    });
  };

  const copyRun = (i: number) =>
    edit({ runs: [...form.runs.slice(0, i + 1), { ...form.runs[i], run_id: nextRunId(form.runs) }, ...form.runs.slice(i + 1)] });

  // Gerätetypen mit Reagenzienkombination für den gewählten Test zuerst
  const forAssay = (deviceTypes.data ?? []).filter((d) => form.assay_id !== null && d.assay_ids.includes(form.assay_id));
  const otherDevices = (deviceTypes.data ?? []).filter((d) => !forAssay.includes(d));
  const knownDevice = (v: string) => (deviceTypes.data ?? []).some((d) => d.device_type === v);

  const issueText = (i: Issue) => {
    const where = [i.ref, i.field && i.code.startsWith("run.") ? tr(`run.${i.field}`) : ""].filter(Boolean).join(" – ");
    const label = i.code === "param.missing" ? study.template.parameters.find((p) => p.key === i.ref)?.label : where;
    return `${tr(`issue.${i.code}`)}${label ? `: ${label}` : ""}`;
  };

  const primary = phase === "draft" ? "design_done" : study.status === "running" ? "done" : "running";
  const transitions = [...study.actions.status_transitions].sort((a, b) => Number(b.to === primary) - Number(a.to === primary));

  return (
    <>
      <div className="study-heading" ref={header}>
        <div className="study-heading-row">
          <button type="button" className="study-secondary" onClick={() => nav("/")}>{t("common.back")}</button>
          <h1>{study.code} <small>{tr(`status.${study.status}`)} · {t("study.version")} {study.version}</small></h1>
          {phase === "draft" && <span>{t("study.group.startAfterDesign")}</span>}
          {beforeStart && <span className={startBlocked ? "warn" : undefined}>{t(startBlocked ? "cover.notReady" : "cover.ready")}</span>}
          {issueCount > 0 && (
            <button type="button" className="study-secondary study-check-link" onClick={() => jumpToSection("checks")}>
              {issueCount} {t(issueCount === 1 ? "study.group.issue" : "study.group.issues")} · {t("study.group.viewChecks")}
            </button>
          )}
        </div>
        {(!readOnly || transitions.length > 0 || study.actions.can_reopen) && (
          <div className="study-heading-row">
            {!readOnly && (
              <>
                <button type="button" disabled={!dirty} onClick={save}>{t("common.save")}</button>
                {phase !== "draft" && dirty && (
                  <input aria-label={t("study.reason")} placeholder={t("study.reason")} value={form.reason}
                    onChange={(e) => edit({ reason: e.target.value })} />
                )}
              </>
            )}
            {transitions.map(({ to, reason_required }) => (
              <button
                type="button" key={to} className={to === primary ? undefined : "study-secondary"}
                disabled={dirty || (to === "design_done" && study.issues.length > 0) || (to === "running" && startBlocked)
                  || (to === "done" && closingBlockers.length > 0)}
                onClick={() => changeStatus(to, reason_required)}
              >
                {transitionLabel(to, reason_required)}
              </button>
            ))}
            {study.actions.can_reopen && <button type="button" disabled={dirty} onClick={reopen}>{t("study.reopenArchived")}</button>}
          </div>
        )}
        {message && <p role={message.ok ? "status" : "alert"} className={message.ok ? undefined : "error"}>{message.text}</p>}
      </div>

      <StudySection title={t("study.group.data")} {...sectionProps("data")}>
        {readOnly && <p className="muted">{t("study.readonly")}</p>}
        <div className="form">
          <label>
            {t("studies.template")}
            <input disabled value={`${study.template.name} (v${study.template.version})`} />
          </label>
          <label>
            {t("study.startCondition")}
            <input disabled value={tr(`start.${study.template.start_condition}`)} />
          </label>
          <label>
            {t("studies.assay")}
            <select disabled={readOnly} value={form.assay_id ?? ""} onChange={(e) => edit({ assay_id: e.target.value ? Number(e.target.value) : null })}>
              <option value="" />
              {assays.data?.map((a) => (
                <option key={a.id} value={a.id}>{a.code}</option>
              ))}
            </select>
          </label>
          <label>
            {t("studies.group")}
            <select disabled={readOnly} value={form.group_id ?? ""} onChange={(e) => edit({ group_id: e.target.value ? Number(e.target.value) : null })}>
              <option value="" />
              {groups.data?.map((g) => (
                <option key={g.id} value={g.id}>{g.code}</option>
              ))}
            </select>
          </label>
          <label>
            {t("studies.owner")}
            <input disabled={readOnly} value={form.owner} onChange={(e) => edit({ owner: e.target.value })} />
          </label>
          <label>
            {t("studies.plannedStart")}
            <input type="date" disabled={readOnly} value={form.planned_start} onChange={(e) => edit({ planned_start: e.target.value })} />
          </label>
          <label className="wide">
            {t("study.comment")}
            <textarea disabled={readOnly} value={form.comment} onChange={(e) => edit({ comment: e.target.value })} />
          </label>
        </div>
        {(study.actions.can_copy || study.actions.can_delete) && (
          <p className="study-data-actions">
            {study.actions.can_copy && <button type="button" className="study-secondary" onClick={copy}>{t("study.copy")}</button>}
            {study.actions.can_delete && <button type="button" className="danger" onClick={remove}>{t("common.delete")}</button>}
          </p>
        )}
      </StudySection>

      <StudySection title={t("study.group.design")} {...sectionProps("design")}>
        {study.template.parameters.length > 0 && (
          <section className="card">
            <h3>{t("study.parameters")}</h3>
            <div className="form">
              {study.template.parameters.map((p) => (
                <label key={p.key}>
                  {p.label}{p.unit && ` (${p.unit})`}
                  <ParamInput
                    p={p}
                    value={form.parameters[p.key]}
                    disabled={readOnly}
                    onChange={(v) => edit({ parameters: { ...form.parameters, [p.key]: v } })}
                  />
                </label>
              ))}
            </div>
          </section>
        )}

        <section className="card">
          <h3>{t("study.runs")}</h3>
          <div className="scroll">
            <table className="runs">
              <thead>
                <tr>
                  {[...TEXT_FIELDS, ...NUMBER_FIELDS].map((f) => (
                    <HelpColumnHeader key={f} help={tr(`runHelp.${f}`)}>{tr(`run.${f}`)}</HelpColumnHeader>
                  ))}
                  <th />
                </tr>
              </thead>
              <tbody>
                {form.runs.map((r, i) => (
                  <tr key={i}>
                    {TEXT_FIELDS.map((f) => (
                      <td key={f}>
                        {f === "device_type" ? (
                          <select
                            disabled={readOnly} value={r.device_type}
                            title={r.device_type && deviceTypes.data && !knownDevice(r.device_type) ? t("study.unknownDevice") : undefined}
                            className={r.device_type && deviceTypes.data && !knownDevice(r.device_type) ? "error" : undefined}
                            onChange={(e) => editRun(i, { device_type: e.target.value })}
                          >
                            <option value="">–</option>
                            {r.device_type && deviceTypes.data && !knownDevice(r.device_type) && (
                              <option value={r.device_type}>{r.device_type} ({t("study.unknownDevice")})</option>
                            )}
                            {forAssay.map((d) => <option key={d.device_type} value={d.device_type}>{d.device_type}</option>)}
                            {otherDevices.map((d) => (
                              <option key={d.device_type} value={d.device_type}>
                                {d.device_type}{form.assay_id !== null ? ` (${t("study.noSetForAssay")})` : ""}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <input disabled={readOnly} value={r[f]} onChange={(e) => editRun(i, { [f]: e.target.value } as Partial<Run>)} />
                        )}
                      </td>
                    ))}
                    {NUMBER_FIELDS.map((f) => (
                      <td key={f}>
                        <input
                          type="number"
                          min={0}
                          step={1}
                          disabled={readOnly}
                          className="narrow"
                          value={r[f] ?? ""}
                          onChange={(e) => editRun(i, { [f]: e.target.value === "" ? null : Number(e.target.value) } as Partial<Run>)}
                        />
                      </td>
                    ))}
                    <td className="actions-cell">
                      {!readOnly && (
                        <>
                          <button onClick={() => copyRun(i)}>{t("study.copyRun")}</button>
                          <button onClick={() => edit({ runs: form.runs.filter((_, j) => j !== i) })}>{t("common.remove")}</button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!readOnly && <p><button onClick={addRun}>{t("study.addRun")}</button></p>}
        </section>

        <MaterialsSection
          studyId={study.id}
          assayId={form.assay_id}
          savedAssayId={study.assay_id}
          assayCodes={Object.fromEntries((assays.data ?? []).map((a) => [a.id, a.code]))}
          foreignMaterials={study.warnings.some((w) => w.code === "material.other_assay")}
          materials={form.materials}
          deviceTypes={[...new Set(form.runs.map((r) => r.device_type).filter(Boolean))]}
          planLots={[...new Set(form.runs.map((r) => r.plan_lot || "Lot 1"))]}
          readOnly={readOnly}
          onChange={(materials) => edit({ materials })}
        />

        <section className="card">
          <h3>{t("study.totals")}{dirty && " *"}</h3>
          <table>
            <thead>
              <tr>
                <th />
                <th className="num">{t("det.total")}</th>
                {Object.keys(study.totals_by_device_type).map((d) => (
                  <th key={d} className="num">{d || "–"}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {TOTAL_ROWS.map((k) => (
                <tr key={k} className={k === "total" ? "total" : undefined}>
                  <td>{tr(`det.${k}`)}</td>
                  <td className="num">{study.totals[k]}</td>
                  {Object.values(study.totals_by_device_type).map((tot, i) => (
                    <td key={i} className="num">{tot[k]}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </StudySection>

      <StudySection title={t("study.group.material")} {...sectionProps("material")}>
        <DemandPanel studyId={study.id} version={study.version} dirty={dirty} />
        {canReserve && study.status !== "draft" && study.status !== "done" && (
          <StudyStockReservations key={`${study.id}-${study.version}`} studyId={study.id} version={study.version} dirty={dirty} onReserved={reload} />
        )}
        {study.status !== "draft" && <CoveragePanel readiness={study.readiness} materialStatus={study.material_status} />}
      </StudySection>

      <StudySection title={t("study.group.checks")} summary={checksSummary} {...sectionProps("checks")}>
        <h3>{t("study.issues")}</h3>
        {study.issues.length === 0 ? (
          <p>{t("study.complete")}</p>
        ) : (
          <ul className="items">
            {study.issues.map((i, n) => <li key={n}>{issueText(i)}</li>)}
          </ul>
        )}
        {startBlocked && (
          <p className="warn">
            {t("cover.notReady")}.{" "}
            <button type="button" className="study-secondary" onClick={() => jumpToSection("material")}>{t("study.group.viewMaterial")}</button>
          </p>
        )}
        {closingBlockers.length > 0 && (
          <>
            <h3>{t("study.group.closingBlocked")}</h3>
            <ul className="items">
              {closingBlockers.map((blocker) => "result_rows" in blocker ? (
                <li key="result-rows">{t("study.group.openResults")}: {blocker.result_rows}</li>
              ) : (
                <li key={blocker.order_line_id}>
                  {t("study.group.openOrder")}: {blocker.article_no} · {blocker.plan_lot} · {blocker.open_units}
                </li>
              ))}
            </ul>
          </>
        )}
        {study.warnings.length > 0 && (
          <>
            <h3>{t("study.warnings")}</h3>
            <ul className="items warn">
              {study.warnings.map((i, n) => <li key={n}>{issueText(i)}</li>)}
            </ul>
          </>
        )}
      </StudySection>

      <StudySection title={t("study.group.history")} {...sectionProps("history")}>
        {study.archived_at && (
          <p className="muted">
            {t("study.archivedInfo")} {new Date(study.archived_at).toLocaleDateString()}
            {study.archive_visible_until && `, ${t("study.visibleUntil")} ${new Date(study.archive_visible_until).toLocaleDateString()}`}
          </p>
        )}
        <h3>{t("study.statusHistory")}</h3>
        {history.error && <p className="error">{history.error}</p>}
        <table>
          <tbody>
            {history.data?.map((e, i) => (
              <tr key={i}>
                <td>{new Date(e.ts).toLocaleString()}</td>
                <td>{e.actor}</td>
                <td>{e.from ? tr(`status.${e.from}`) : "–"} → {tr(`status.${e.to}`)}</td>
                <td>{t("study.version")} {e.study_version}</td>
                <td>{e.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {study.actions.can_view_versions && (
          <>
            <h3>{t("study.versions")}</h3>
            {versions.error && <p className="error">{versions.error}</p>}
            <table>
              <tbody>
                {versions.data?.map((v) => (
                  <tr key={v.version}>
                    <td>{v.version}</td>
                    <td>{new Date(v.ts).toLocaleString()}</td>
                    <td>{v.actor}</td>
                    <td>{v.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </StudySection>
    </>
  );
}
