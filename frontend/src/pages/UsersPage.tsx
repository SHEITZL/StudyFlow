import { useState, type FormEvent } from "react";
import { send, type Group, type User } from "../api";
import { useMe } from "../auth";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

const ROLES: User["role"][] = ["admin", "superuser", "user"];

export default function UsersPage() {
  const { t } = useI18n();
  const me = useMe().user;
  const { data, error, reload } = useFetch<User[]>("/users");
  const groups = useFetch<Group[]>("/groups");
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [role, setRole] = useState<User["role"]>("user");
  const [groupId, setGroupId] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  async function run(action: () => Promise<unknown>) {
    setFormError(null);
    try {
      await action();
      reload();
    } catch (e) {
      setFormError((e as Error).message);
    }
  }

  function add(e: FormEvent) {
    e.preventDefault();
    run(async () => {
      await send("POST", "/users", { username, display_name: displayName, role, group_id: groupId ? Number(groupId) : null });
      setUsername("");
      setDisplayName("");
      setGroupId("");
    });
  }

  const groupSelect = (value: number | null | string, onChange: (v: number | null) => void) => (
    <select value={value ?? ""} title={t("users.group")} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="">{t("users.noGroup")}</option>
      {groups.data?.filter((g) => g.active || g.id === value).map((g) => <option key={g.id} value={g.id}>{g.code}</option>)}
    </select>
  );

  return (
    <>
      <h1>{t("users.title")}</h1>
      <form className="toolbar" onSubmit={add}>
        <input required value={username} placeholder={t("users.username")} onChange={(e) => setUsername(e.target.value)} />
        <input value={displayName} placeholder={t("users.displayName")} onChange={(e) => setDisplayName(e.target.value)} />
        <select value={role} onChange={(e) => setRole(e.target.value as User["role"])}>
          {ROLES.map((r) => (
            <option key={r} value={r}>{t(`role.${r}`)}</option>
          ))}
        </select>
        {groupSelect(groupId, (v) => setGroupId(v === null ? "" : String(v)))}
        <button type="submit">{t("common.add")}</button>
      </form>
      {(error || formError) && <p className="error">{error || formError}</p>}
      {data && (
        <table>
          <thead>
            <tr>
              <th>{t("users.username")}</th>
              <th>{t("users.displayName")}</th>
              <th>{t("common.role")}</th>
              <th>{t("users.group")}</th>
              <th>{t("common.status")}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((u) => (
              <tr key={u.id} className={u.active ? undefined : "muted"}>
                <td>{u.username}</td>
                <td>{u.display_name}</td>
                <td>
                  <select
                    value={u.role}
                    disabled={u.id === me.id}
                    onChange={(e) => run(() => send("PATCH", `/users/${u.id}`, { role: e.target.value }))}
                  >
                    {ROLES.map((r) => (
                      <option key={r} value={r}>{t(`role.${r}`)}</option>
                    ))}
                  </select>
                </td>
                <td>{groupSelect(u.group_id, (v) => run(() => send("PATCH", `/users/${u.id}`, { group_id: v })))}</td>
                <td>
                  <button disabled={u.id === me.id} onClick={() => run(() => send("PATCH", `/users/${u.id}`, { active: !u.active }))}>
                    {u.active ? t("common.active") : t("common.inactive")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
