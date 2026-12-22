import type { Run, RunNumberField } from "./api";

export const RUN_NUMBER_FIELDS: RunNumberField[] = [
  "samples", "sample_replicates", "pos_controls", "pos_replicates", "neg_controls", "neg_replicates",
  "calib_curves", "calib_points", "calib_replicates", "curve_controls", "cc_replicates",
];

export const SCHEDULE_FIELDS = ["timepoint", "instrument", "block_id"] as const;

type Member = { run: Run; index: number };

export interface RunGroup {
  id: string;
  members: Member[];
}

export function idSequence(prefix: string, ids: string[]): () => string {
  const used = new Set(ids);
  let number = used.size;
  for (const id of used) {
    const suffix = id.slice(prefix.length);
    if (!id.startsWith(prefix) || !/^\d+$/.test(suffix)) continue;
    const value = Number(suffix);
    if (Number.isSafeInteger(value)) number = Math.max(number, value);
  }
  return () => {
    let id: string;
    do {
      number = number === Number.MAX_SAFE_INTEGER ? 1 : number + 1;
      id = `${prefix}${number}`;
    } while (used.has(id));
    used.add(id);
    return id;
  };
}

export function prepareRunGroups(runs: Run[]): Run[] {
  const newGroupId = idSequence("G", runs.flatMap((run) => run.run_group_id ? [run.run_group_id] : []));
  const assigned = new Set<string>();
  const groupIds = new Map<string, string>();
  return runs.map((run) => {
    const key = JSON.stringify([
      run.run_group_id || "", run.plan_lot, run.device_type, run.condition, ...RUN_NUMBER_FIELDS.map((field) => run[field]),
    ]);
    let id = groupIds.get(key);
    if (!id) {
      id = run.run_group_id && !assigned.has(run.run_group_id) ? run.run_group_id : newGroupId();
      assigned.add(id);
      groupIds.set(key, id);
    }
    return { ...run, run_group_id: id };
  });
}

export function collectRunGroups(runs: Run[]): RunGroup[] {
  const groups = new Map<string, RunGroup>();
  runs.forEach((run, index) => {
    const id = run.run_group_id!;
    const group = groups.get(id) ?? { id, members: [] };
    group.members.push({ run, index });
    groups.set(id, group);
  });
  return [...groups.values()];
}

export function resizeRunGroup(runs: Run[], group: RunGroup, count: number): Run[] {
  if (count < group.members.length) {
    const dropped = new Set(group.members.slice(count).map(({ index }) => index));
    return runs.filter((_, index) => !dropped.has(index));
  }

  const last = group.members[group.members.length - 1];
  const pattern = { ...last.run };
  for (const field of SCHEDULE_FIELDS) {
    if (group.members.some(({ run }) => run[field] !== pattern[field])) pattern[field] = "";
  }
  const nextId = idSequence("R", runs.map((run) => run.run_id));
  const added = Array.from({ length: count - group.members.length }, () => ({ ...pattern, run_id: nextId() }));
  return [...runs.slice(0, last.index + 1), ...added, ...runs.slice(last.index + 1)];
}
