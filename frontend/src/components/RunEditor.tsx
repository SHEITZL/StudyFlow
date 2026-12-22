import { Fragment, useState } from "react";
import type { DeviceType, Run, RunNumberField, RunTextField } from "../api";
import { useI18n } from "../i18n";
import { collectRunGroups, idSequence, resizeRunGroup, RUN_NUMBER_FIELDS, SCHEDULE_FIELDS } from "../runGroups";
import { useFetch } from "../useFetch";
import HelpColumnHeader from "./HelpColumnHeader";

const TEXT_FIELDS = ["plan_lot", "timepoint", "condition", "instrument", "device_type", "block_id"] as const satisfies readonly RunTextField[];
const EMPTY_RUN = {
  run_id: "",
  ...Object.fromEntries(TEXT_FIELDS.map((field) => [field, ""])),
  ...Object.fromEntries(RUN_NUMBER_FIELDS.map((field) => [field, null])),
} as Run;

type DeviceOption = { device_type: string; label: string };
type ScheduleField = typeof SCHEDULE_FIELDS[number];

export default function RunEditor({ runs, defaults, readOnly, assayId = null, onChange }: {
  runs: Run[];
  defaults: Partial<Record<RunNumberField, number>>;
  readOnly: boolean;
  assayId?: number | null;
  onChange: (runs: Run[]) => void;
}) {
  const { t, tr } = useI18n();
  const { data: devices } = useFetch<DeviceType[]>("/device-types");
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const groups = collectRunGroups(runs);
  const forAssay = (devices ?? []).filter((d) => assayId !== null && d.assay_ids.includes(assayId));
  const otherDevices = (devices ?? []).filter((d) => !forAssay.includes(d));
  const deviceOptions = [
    ...forAssay.map((d) => ({ device_type: d.device_type, label: d.device_type })),
    ...otherDevices.map((d) => ({
      device_type: d.device_type,
      label: assayId === null ? d.device_type : `${d.device_type} (${t("study.noSetForAssay")})`,
    })),
  ];

  const newRunId = () => idSequence("R", runs.map((run) => run.run_id))();
  const newGroupId = () => idSequence("G", groups.map((group) => group.id))();
  const editRun = (index: number, patch: Partial<Run>) =>
    onChange(runs.map((run, i) => (i === index ? { ...run, ...patch } : run)));

  function setGroupOpen(id: string, open: boolean) {
    setExpanded((current) => {
      const next = new Set(current);
      if (open) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function addGroup() {
    const last = runs[runs.length - 1];
    onChange([...runs, {
      ...EMPTY_RUN,
      ...defaults,
      run_id: newRunId(),
      run_group_id: newGroupId(),
      plan_lot: last?.plan_lot ?? "Lot 1",
      device_type: last?.device_type ?? "",
    }]);
  }

  function copyRun(index: number) {
    const copy = { ...runs[index], run_id: newRunId(), run_group_id: newGroupId() };
    onChange([...runs.slice(0, index + 1), copy, ...runs.slice(index + 1)]);
  }

  function detachRun(index: number) {
    const id = newGroupId();
    editRun(index, { run_group_id: id });
    setGroupOpen(id, true);
  }

  return (
    <>
      {groups.length > 0 && (
        <div className="scroll">
          <table className="runs run-groups">
            <thead>
              <tr>
                <HelpColumnHeader help={t("runGroup.expandHelp")}>{t("runGroup.header")}</HelpColumnHeader>
                <HelpColumnHeader help={t("runGroup.countHelp")}>{t("runGroup.count")}</HelpColumnHeader>
                {[...TEXT_FIELDS, ...RUN_NUMBER_FIELDS].map((field) => (
                  <HelpColumnHeader key={field} help={tr(`runHelp.${field}`)}>{tr(`run.${field}`)}</HelpColumnHeader>
                ))}
                {!readOnly && <th />}
              </tr>
            </thead>
            <tbody>
              {groups.map((group) => {
                const { run } = group.members[0];
                const label = run.run_id || t("runGroup.unnamed");
                const open = expanded.has(group.id);
                const mixed = SCHEDULE_FIELDS.filter((field) => group.members.some((member) => member.run[field] !== run[field]));
                return (
                  <Fragment key={group.id}>
                    <tr className="run-group-row">
                      <td>
                        <button
                          className="run-group-toggle" type="button" aria-expanded={open}
                          aria-label={`${t(open ? "runGroup.hide" : "runGroup.show")} ${label}`}
                          onClick={() => setGroupOpen(group.id, !open)}
                        >
                          <span aria-hidden="true">{open ? "▾" : "▸"}</span> {label}
                        </button>
                      </td>
                      <td>
                        <RunCount
                          label={`${t("runGroup.count")} ${label}`} count={group.members.length} readOnly={readOnly}
                          onChange={(count) => onChange(resizeRunGroup(runs, group, count))}
                        />
                      </td>
                      <RunCells
                        run={run} label={label} mixed={mixed} readOnly={readOnly} deviceOptions={deviceOptions} devicesLoaded={!!devices}
                        onChange={(patch) => onChange(runs.map((member) =>
                          member.run_group_id === group.id ? { ...member, ...patch } : member))}
                      />
                      {!readOnly && (
                        <td className="actions-cell">
                          <button
                            type="button"
                            onClick={() => {
                              onChange(runs.filter((member) => member.run_group_id !== group.id));
                              setGroupOpen(group.id, false);
                            }}
                          >{t("runGroup.remove")}</button>
                        </td>
                      )}
                    </tr>
                    {open && group.members.map(({ run: member, index }) => (
                      <tr className="run-member-row" key={index}>
                        <td>
                          <div className="run-member-id">
                            <input
                              aria-label={`${tr("run.run_id")} (${index + 1})`} title={tr("runHelp.run_id")}
                              maxLength={50} disabled={readOnly} value={member.run_id}
                              onChange={(e) => editRun(index, { run_id: e.target.value })}
                            />
                            {!readOnly && group.members.length > 1 && (
                              <button type="button" onClick={() => detachRun(index)}>{t("runGroup.detach")}</button>
                            )}
                          </div>
                        </td>
                        <td />
                        <RunCells
                          run={member} label={member.run_id} member readOnly={readOnly}
                          deviceOptions={deviceOptions} devicesLoaded={!!devices} onChange={(patch) => editRun(index, patch)}
                        />
                        {!readOnly && (
                          <td className="actions-cell">
                            <button type="button" onClick={() => copyRun(index)}>{t("study.copyRun")}</button>
                            <button
                              type="button" onClick={() => onChange(runs.filter((_, i) => i !== index))}
                            >{t("common.remove")}</button>
                          </td>
                        )}
                      </tr>
                    ))}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {!readOnly && <p><button type="button" onClick={addGroup}>{t("runGroup.add")}</button></p>}
    </>
  );
}

function RunCount({ count, label, readOnly, onChange }: {
  count: number;
  label: string;
  readOnly: boolean;
  onChange: (count: number) => void;
}) {
  const { t } = useI18n();
  const [input, setInput] = useState<string | null>(null);
  if (readOnly) return <>{count}</>;
  return (
    <input
      className="run-group-count" aria-label={label} title={t("runGroup.countHelp")}
      type="number" min={1} max={Math.max(10_000, count)} step={1} required value={input ?? count}
      onChange={(e) => setInput(e.target.value)}
      onBlur={(e) => {
        const { validity, valueAsNumber } = e.currentTarget;
        if (validity.valid && valueAsNumber !== count) onChange(valueAsNumber);
        setInput(null);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") setInput(null);
        if (e.key === "Enter") {
          e.preventDefault();
          if (e.currentTarget.reportValidity()) e.currentTarget.blur();
        }
      }}
    />
  );
}

function RunCells({ run, label, readOnly, deviceOptions, devicesLoaded, mixed = [], member = false, onChange }: {
  run: Run;
  label: string;
  readOnly: boolean;
  deviceOptions: DeviceOption[];
  devicesLoaded: boolean;
  mixed?: ScheduleField[];
  member?: boolean;
  onChange: (patch: Partial<Run>) => void;
}) {
  const { t, tr } = useI18n();
  const fieldLabel = (field: RunTextField | RunNumberField) => `${tr(`run.${field}`)} (${label})`;
  const missingDevice = !!run.device_type && !deviceOptions.some((d) => d.device_type === run.device_type);
  const unknownDevice = missingDevice && devicesLoaded;

  return (
    <>
      {TEXT_FIELDS.map((field) => {
        const scheduled = SCHEDULE_FIELDS.some((key) => key === field);
        return (
          <td key={field}>
            {mixed.some((key) => key === field) ? (
              <span className="run-group-mixed">{t("runGroup.mixed")}</span>
            ) : readOnly || (member && !scheduled) ? (
              run[field] || "–"
            ) : field === "device_type" ? (
              <select
                aria-label={fieldLabel(field)} value={run.device_type}
                title={unknownDevice ? t("study.unknownDevice") : undefined}
                className={unknownDevice ? "error" : undefined}
                onChange={(e) => onChange({ device_type: e.target.value })}
              >
                <option value="">–</option>
                {missingDevice && (
                  <option value={run.device_type}>
                    {run.device_type}{unknownDevice ? ` (${t("study.unknownDevice")})` : ""}
                  </option>
                )}
                {deviceOptions.map((d) => <option key={d.device_type} value={d.device_type}>{d.label}</option>)}
              </select>
            ) : (
              <input
                aria-label={fieldLabel(field)} value={run[field]}
                maxLength={field === "block_id" || field === "plan_lot" ? 50 : 100}
                onChange={(e) => onChange({ [field]: e.target.value })}
              />
            )}
          </td>
        );
      })}
      {RUN_NUMBER_FIELDS.map((field) => (
        <td key={field} className={readOnly || member ? "num" : undefined}>
          {readOnly || member ? (run[field] ?? "–") : (
            <input
              aria-label={fieldLabel(field)} type="number" min={0} step={1} className="narrow" value={run[field] ?? ""}
              onChange={(e) => onChange({ [field]: e.target.value === "" ? null : Number(e.target.value) })}
            />
          )}
        </td>
      ))}
    </>
  );
}
