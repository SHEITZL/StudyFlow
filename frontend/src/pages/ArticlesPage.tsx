import { useState, type FormEvent } from "react";
import { send, type Article } from "../api";
import { useCan } from "../auth";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

type Draft = Partial<Article> & { article_no: string; name: string };
const EMPTY: Draft = {
  article_no: "",
  name: "",
  category: "",
  platform: "",
  material_unit: "",
  consumption_per_material_unit: 1,
  material_units_per_package: 1,
};

export default function ArticlesPage() {
  const { t } = useI18n();
  const canEdit = useCan("RM-16");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const { data, error, reload } = useFetch<Article[]>(`/articles?q=${encodeURIComponent(query)}&limit=300`);
  const [draft, setDraft] = useState<(Draft & { id?: number }) | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!draft) return;
    setFormError(null);
    try {
      if (draft.id) {
        const { id, article_no: _no, ...patch } = draft as Article;
        await send("PATCH", `/articles/${id}`, patch);
      } else {
        await send("POST", "/articles", draft);
      }
      setDraft(null);
      reload();
    } catch (err) {
      setFormError((err as Error).message);
    }
  }

  const field = <K extends keyof Draft>(key: K, label: string, type: "text" | "number" = "text", disabled = false) => (
    <label>
      {label}
      <input
        type={type}
        value={(draft?.[key] as string | number | null | undefined) ?? ""}
        disabled={disabled}
        min={type === "number" ? 0 : undefined}
        step={type === "number" ? "any" : undefined}
        onChange={(e) =>
          setDraft({ ...draft!, [key]: type === "number" ? (e.target.value === "" ? null : Number(e.target.value)) : e.target.value })
        }
      />
    </label>
  );

  return (
    <>
      <h1>{t("articles.title")}</h1>
      <form
        className="toolbar"
        onSubmit={(e) => {
          e.preventDefault();
          setQuery(q);
        }}
      >
        <input value={q} placeholder={t("common.search")} onChange={(e) => setQ(e.target.value)} />
        <button type="submit">{t("common.search")}</button>
        {canEdit && <button type="button" onClick={() => setDraft({ ...EMPTY })}>{t("common.new")}</button>}
      </form>

      {draft && (
        <form className="card form" onSubmit={save}>
          {field("article_no", t("articles.no"), "text", Boolean(draft.id))}
          {field("name", t("common.name"))}
          {field("category", t("articles.category"))}
          {field("platform", t("articles.platform"))}
          {field("material_unit", t("articles.materialUnit"))}
          {field("consumption_per_material_unit", t("articles.perUnit"), "number")}
          {field("material_units_per_package", t("articles.perPackage"), "number")}
          {field("lead_time_days", t("articles.leadTime"), "number")}
          <label className="check">
            <input
              type="checkbox"
              checked={Boolean(draft.is_placeholder)}
              onChange={(e) => setDraft({ ...draft, is_placeholder: e.target.checked })}
            />
            {t("articles.placeholder")}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={Boolean(draft.is_semi_finished)}
              onChange={(e) => setDraft({ ...draft, is_semi_finished: e.target.checked })}
            />
            {t("articles.semiFinished")}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={Boolean(draft.dual_lot)}
              onChange={(e) => setDraft({ ...draft, dual_lot: e.target.checked })}
            />
            {t("articles.dualLot")}
          </label>
          {formError && <p className="error">{formError}</p>}
          <div className="actions">
            <button type="submit">{t("common.save")}</button>
            <button type="button" onClick={() => setDraft(null)}>{t("common.cancel")}</button>
          </div>
        </form>
      )}

      {error && <p className="error">{error}</p>}
      {!data && !error && <p>{t("common.loading")}</p>}
      {data && (
        <table>
          <thead>
            <tr>
              <th>{t("articles.no")}</th>
              <th>{t("common.name")}</th>
              <th>{t("articles.category")}</th>
              <th>{t("articles.platform")}</th>
              <th>{t("articles.materialUnit")}</th>
              <th className="num">{t("articles.perUnit")}</th>
              <th className="num">{t("articles.perPackage")}</th>
              {canEdit && <th />}
            </tr>
          </thead>
          <tbody>
            {data.map((a) => (
              <tr key={a.id} className={a.is_placeholder ? "muted" : undefined}>
                <td>{a.article_no}</td>
                <td>{a.name}</td>
                <td>{a.category}</td>
                <td>{a.platform}</td>
                <td>{a.material_unit}</td>
                <td className="num">{a.consumption_per_material_unit}</td>
                <td className="num">{a.material_units_per_package}</td>
                {canEdit && (
                  <td>
                    <button onClick={() => setDraft({ ...a })}>{t("common.edit")}</button>
                  </td>
                )}
              </tr>
            ))}
            {data.length === 0 && (
              <tr>
                <td colSpan={8}>{t("common.none")}</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
    </>
  );
}
