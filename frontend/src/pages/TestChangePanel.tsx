import { useEffect, useMemo, useState } from "react";
import { send, type AssaySet, type Material } from "../api";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";
import { blankMaterial } from "./MaterialsSection";

type Action = "replace" | "keep" | "remove" | "add" | "manual";

interface Row {
  device: string;
  role: string;
  action: Action;
  index: number | null; // Position in der Materialliste; null bei "add"
  before: { id: number; no: string; name: string } | null;
  after: { id: number; no: string; name: string } | null;
}

interface Conflict {
  device_type: string;
  article_id: number;
  conflicts: { open_order_lines: number; assigned_units: number; consumed_units: number };
}

interface Props {
  studyId: number;
  assayId: number;
  assayCode: string;
  fromCode: string;
  materials: Material[];
  runDevices: string[];
  onApply: (materials: Material[]) => void;
  onClose: () => void;
}

/** Stellt die Reagenzien einer Studie nach einem Testwechsel auf eine Kombination des neuen Tests um. */
export default function TestChangePanel({ studyId, assayId, assayCode, fromCode, materials, runDevices, onApply, onClose }: Props) {
  const { t, tr } = useI18n();
  const sets = useFetch<AssaySet[]>("/assay-sets");
  const [override, setOverride] = useState<Record<string, string>>({});
  const [conflicts, setConflicts] = useState<Conflict[]>([]);

  const active = useMemo(() => (sets.data ?? []).filter((s) => s.active), [sets.data]);
  const devices = useMemo(
    () => [...new Set([...materials.map((m) => m.device_type), ...runDevices].filter(Boolean))].sort(),
    [materials, runDevices],
  );

  // Vorgeschlagene Kombination: gleichartige Variante (z. B. _L) wie die bisher am besten passende Kombination
  const suggested = useMemo(() => {
    const out: Record<string, string> = {};
    for (const device of devices) {
      const own = active.filter((s) => s.assay_id === assayId && s.device_type === device);
      if (!own.length) continue;
      const ids = new Set(materials.filter((m) => m.device_type === device).map((m) => m.article_id));
      const best = active
        .filter((s) => s.device_type === device && s.assay_id !== assayId)
        .map((s) => ({ s, hits: s.items.filter((i) => ids.has(i.article_id)).length }))
        .sort((a, b) => b.hits - a.hits)[0];
      const suffix = best && best.hits > 0 && best.s.code.startsWith(best.s.assay_code) ? best.s.code.slice(best.s.assay_code.length) : null;
      out[device] = (suffix !== null && own.find((s) => s.code === assayCode + suffix)?.code) || own[0].code;
    }
    return out;
  }, [active, devices, materials, assayId, assayCode]);
  const chosen = { ...suggested, ...override };

  const rows = useMemo(() => {
    const out: Row[] = [];
    for (const device of devices) {
      const target = active.find((s) => s.code === chosen[device]);
      if (!target) continue;
      const fromSets = new Set(active.filter((s) => s.device_type === device).flatMap((s) => s.items.map((i) => i.article_id)));
      const byRole = new Map(target.items.map((i) => [i.role, i]));
      const art = (i: { article_id: number; article_no: string; article_name: string }) => ({ id: i.article_id, no: i.article_no, name: i.article_name });
      materials.forEach((m, index) => {
        if (m.device_type !== device) return;
        const before = { id: m.article_id, no: m.article_no ?? String(m.article_id), name: m.article_name ?? "" };
        const item = byRole.get(m.role);
        if (!fromSets.has(m.article_id)) out.push({ device, role: m.role, action: "manual", index, before, after: before });
        else if (!item) out.push({ device, role: m.role, action: "remove", index, before, after: null });
        else out.push({ device, role: m.role, action: item.article_id === m.article_id ? "keep" : "replace", index, before, after: art(item) });
      });
      for (const item of target.items) {
        const covered = out.some((r) => r.device === device && r.after?.id === item.article_id && r.action !== "remove")
          || out.some((r) => r.device === device && r.role === item.role && (r.action === "replace" || r.action === "keep"));
        if (!covered) out.push({ device, role: item.role, action: "add", index: null, before: null, after: art(item) });
      }
    }
    return out;
  }, [devices, active, chosen, materials]);

  const affected = rows.filter((r) => r.action === "replace" || r.action === "remove").map((r) => ({ device_type: r.device, article_id: r.before!.id }));
  const affectedKey = JSON.stringify(affected);
  useEffect(() => {
    if (!affected.length) return setConflicts([]);
    send<Conflict[]>("POST", `/studies/${studyId}/material-conflicts`, { items: affected }).then(setConflicts).catch(() => setConflicts([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [studyId, affectedKey]);

  const conflictText = (r: Row) => {
    const c = conflicts.find((x) => x.device_type === r.device && x.article_id === r.before?.id)?.conflicts;
    if (!c) return "";
    return [
      c.open_order_lines ? `${c.open_order_lines} ${t("sets.openOrders")}` : "",
      c.assigned_units ? `${c.assigned_units} ${t("sets.assigned")}` : "",
      c.consumed_units ? `${c.consumed_units} ${t("sets.consumed")}` : "",
    ].filter(Boolean).join(", ");
  };

  function apply() {
    const source = (device: string) => `${t("tc.source")} ${fromCode || "?"} → ${assayCode} (${chosen[device]})`;
    const byIndex = new Map(rows.filter((r) => r.index !== null).map((r) => [r.index!, r]));
    const next: Material[] = [];
    materials.forEach((m, i) => {
      const r = byIndex.get(i);
      if (r?.action === "remove") return;
      if (r?.action === "replace") {
        next.push({ ...m, article_id: r.after!.id, article_no: r.after!.no, article_name: r.after!.name, lot_binding: {}, source: source(r.device) });
      } else next.push(m);
    });
    for (const r of rows.filter((x) => x.action === "add")) {
      next.push(blankMaterial(r.after!.id, r.role, r.device, { article_no: r.after!.no, article_name: r.after!.name, source: source(r.device) }));
    }
    onApply(next);
  }

  const label = (a: Row["before"]) => (a ? `${a.no} – ${a.name}` : "–");

  return (
    <section className="card material">
      <h2>{t("tc.title")} {assayCode}</h2>
      <p className="muted">{t("tc.hint")}</p>
      {!sets.data && <p>{t("common.loading")}</p>}
      {sets.data && devices.map((device) => {
        const own = active.filter((s) => s.assay_id === assayId && s.device_type === device);
        return (
          <div key={device}>
            <h3>{device}</h3>
            {own.length === 0 ? (
              <p className="warn">{t("tc.noSet")}</p>
            ) : (
              <>
                <label>
                  {t("tc.set")}{" "}
                  <select value={chosen[device]} onChange={(e) => setOverride({ ...override, [device]: e.target.value })}>
                    {own.map((s) => <option key={s.code} value={s.code}>{s.code}</option>)}
                  </select>
                </label>
                <table>
                  <thead>
                    <tr>
                      <th>{t("common.role")}</th>
                      <th>{t("tc.before")}</th>
                      <th>{t("tc.after")}</th>
                      <th>{t("tc.action")}</th>
                      <th>{t("sets.conflicts")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.filter((r) => r.device === device).map((r, n) => (
                      <tr key={n} className={r.action === "keep" || r.action === "manual" ? "muted" : undefined}>
                        <td>{tr(`reagent.${r.role}`)}</td>
                        <td>{label(r.before)}</td>
                        <td>{label(r.after)}</td>
                        <td><strong>{tr(`tc.${r.action}`)}</strong></td>
                        <td className="warn">{conflictText(r)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </div>
        );
      })}
      <div className="actions">
        <button disabled={!rows.some((r) => r.action !== "keep" && r.action !== "manual")} onClick={apply}>{t("tc.apply")}</button>
        <button onClick={onClose}>{t("common.cancel")}</button>
      </div>
    </section>
  );
}
