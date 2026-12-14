import { Fragment, useState } from "react";
import type { AssaySet } from "../api";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

export default function AssaySetsPage() {
  const { t } = useI18n();
  const { data, error } = useFetch<AssaySet[]>("/assay-sets");
  const [open, setOpen] = useState<number | null>(null);

  return (
    <>
      <h1>{t("sets.title")}</h1>
      {error && <p className="error">{error}</p>}
      {!data && !error && <p>{t("common.loading")}</p>}
      {data && (
        <table>
          <thead>
            <tr>
              <th>{t("sets.code")}</th>
              <th>{t("sets.assay")}</th>
              <th>{t("sets.device")}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((s) => (
              <Fragment key={s.id}>
                <tr className="clickable" onClick={() => setOpen(open === s.id ? null : s.id)}>
                  <td>{s.code}</td>
                  <td>{s.assay_code}</td>
                  <td>{s.device_type}</td>
                </tr>
                {open === s.id && (
                  <tr>
                    <td colSpan={3}>
                      <ul className="items">
                        {s.items.map((i) => (
                          <li key={i.role}>
                            <code>{i.role}</code> {i.article_no} – {i.article_name}
                          </li>
                        ))}
                      </ul>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
            {data.length === 0 && (
              <tr>
                <td colSpan={3}>{t("common.none")}</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
    </>
  );
}
