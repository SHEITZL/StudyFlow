import { useId, useState, type FormEvent } from "react";
import { send, type Article } from "../api";
import { useCan } from "../auth";
import HelpHint from "../components/HelpHint";
import { useI18n, type MessageKey } from "../i18n";
import { useFetch } from "../useFetch";

type Draft = Partial<Article> & { article_no: string; name: string };
type ArticleHelp = Extract<MessageKey, `articleHelp.${string}`>;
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
  const helpPrefix = useId();
  const showHelp = draft !== null && draft.id === undefined;
  const helpId = (hint: ArticleHelp) => `${helpPrefix}-${hint}`;
  const describedBy = (hint: ArticleHelp) => showHelp ? helpId(hint) : undefined;

  const caption = (label: string, hint: ArticleHelp) => {
    if (!showHelp) return label;
    const text = t(hint);
    return <span title={text}>{label}<HelpHint description={{ id: helpId(hint), text }} /></span>;
  };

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

  const field = <K extends keyof Draft>(key: K, label: string, hint: ArticleHelp, type: "text" | "number" = "text", disabled = false) => (
    <label>
      {caption(label, hint)}
      <input
        type={type}
        aria-describedby={describedBy(hint)}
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
          {field("article_no", t("articles.no"), "articleHelp.no", "text", Boolean(draft.id))}
          {field("name", t("common.name"), "articleHelp.name")}
          {field("category", t("articles.category"), "articleHelp.category")}
          {field("platform", t("articles.platform"), "articleHelp.platform")}
          {field("material_unit", t("articles.materialUnit"), "articleHelp.materialUnit")}
          {field("consumption_per_material_unit", t("articles.perUnit"), "articleHelp.perUnit", "number")}
          {field("material_units_per_package", t("articles.perPackage"), "articleHelp.perPackage", "number")}
          {field("lead_time_days", t("articles.leadTime"), "articleHelp.leadTime", "number")}
          <label className="check">
            <input
              type="checkbox"
              aria-describedby={describedBy("articleHelp.placeholder")}
              checked={Boolean(draft.is_placeholder)}
              onChange={(e) => setDraft({ ...draft, is_placeholder: e.target.checked })}
            />
            {caption(t("articles.placeholder"), "articleHelp.placeholder")}
          </label>
          <label className="check">
            <input
              type="checkbox"
              aria-describedby={describedBy("articleHelp.semiFinished")}
              checked={Boolean(draft.is_semi_finished)}
              onChange={(e) => setDraft({ ...draft, is_semi_finished: e.target.checked })}
            />
            {caption(t("articles.semiFinished"), "articleHelp.semiFinished")}
          </label>
          <label className="check">
            <input
              type="checkbox"
              aria-describedby={describedBy("articleHelp.dualLot")}
              checked={Boolean(draft.dual_lot)}
              onChange={(e) => setDraft({ ...draft, dual_lot: e.target.checked })}
            />
            {caption(t("articles.dualLot"), "articleHelp.dualLot")}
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
