import type { AuditEntry } from "../api";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

function changed(e: AuditEntry): string {
  const keys = Object.keys(e.new_value ?? e.old_value ?? {});
  if (e.action !== "update") return "";
  return keys.filter((k) => JSON.stringify(e.old_value?.[k]) !== JSON.stringify(e.new_value?.[k])).join(", ");
}

export default function AuditPage() {
  const { t } = useI18n();
  const { data, error } = useFetch<AuditEntry[]>("/audit?limit=300");

  return (
    <>
      <h1>{t("audit.title")}</h1>
      {error && <p className="error">{error}</p>}
      {data && (
        <table>
          <thead>
            <tr>
              <th>{t("common.time")}</th>
              <th>{t("audit.actor")}</th>
              <th>{t("audit.action")}</th>
              <th>{t("audit.entity")}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((e) => (
              <tr key={e.id}>
                <td>{new Date(e.ts).toLocaleString()}</td>
                <td>{e.actor}</td>
                <td>{e.action}</td>
                <td>
                  {e.entity_type} #{e.entity_id} {changed(e) && <small>({changed(e)})</small>}
                </td>
              </tr>
            ))}
            {data.length === 0 && (
              <tr>
                <td colSpan={4}>{t("common.none")}</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
    </>
  );
}
