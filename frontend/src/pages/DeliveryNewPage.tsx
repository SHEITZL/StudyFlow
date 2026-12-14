import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, type Article, type DeliveryDetail, type Suggestions } from "../api";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

interface Line {
  articleNo: string;
  article?: Article;
  suggestions?: Suggestions;
  lot_fr: string;
  lot_ua: string;
  expiry_date: string;
  bulk_manufacture_date: string;
  quantity: string;
  unit: string;
  location: string;
  allocations: Record<number, string>;
}

const blank = (): Line => ({
  articleNo: "", lot_fr: "", lot_ua: "", expiry_date: "", bulk_manufacture_date: "", quantity: "", unit: "", location: "", allocations: {},
});

export default function DeliveryNewPage() {
  const { t, tr } = useI18n();
  const nav = useNavigate();
  const articles = useFetch<Article[]>("/articles?limit=2000");
  const [delivered_on, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [reference, setReference] = useState("");
  const [comment, setComment] = useState("");
  const [lines, setLines] = useState<Line[]>([blank()]);
  const [error, setError] = useState<string | null>(null);

  const patch = (i: number, p: Partial<Line>) => setLines(lines.map((l, j) => (j === i ? { ...l, ...p } : l)));

  async function pickArticle(i: number, no: string) {
    const article = articles.data?.find((a) => a.article_no === no.trim());
    if (!article) return patch(i, { articleNo: no, article: undefined, suggestions: undefined });
    try {
      const suggestions = await api<Suggestions>(`/deliveries/suggestions?article_id=${article.id}`);
      patch(i, { articleNo: no, article, suggestions, unit: suggestions.units[0] ?? "", allocations: {} });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function fill(i: number) {
    const l = lines[i];
    let rest = Number(l.quantity) || 0;
    const alloc: Record<number, string> = {};
    for (const s of l.suggestions?.lines ?? []) {
      if (rest <= 0 || s.unit !== l.unit) continue;
      const take = Math.min(rest, s.open_quantity);
      alloc[s.order_line_id] = String(take);
      rest -= take;
    }
    patch(i, { allocations: alloc });
  }

  async function book() {
    setError(null);
    try {
      const body = {
        delivered_on, reference, comment,
        lines: lines.map((l) => ({
          article_id: l.article?.id,
          lot_fr: l.lot_fr || null,
          lot_ua: l.lot_ua || null,
          expiry_date: l.expiry_date || null,
          bulk_manufacture_date: l.bulk_manufacture_date || null,
          quantity: Number(l.quantity),
          unit: l.unit,
          location: l.location,
          allocations: Object.entries(l.allocations)
            .filter(([, q]) => Number(q) > 0)
            .map(([id, q]) => ({ order_line_id: Number(id), quantity: Number(q) })),
        })),
      };
      const d = await api<DeliveryDetail>("/deliveries", { method: "POST", body: JSON.stringify(body) });
      nav(`/deliveries/${d.id}`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) {
        try {
          const detail = JSON.parse(e.detail);
          if (detail.code) return setError(tr(`delivery.err.${detail.code}`));
        } catch {
          /* kein JSON */
        }
      }
      setError((e as Error).message);
    }
  }

  return (
    <>
      <p><button onClick={() => nav("/deliveries")}>{t("common.back")}</button></p>
      <h1>{t("delivery.new")}</h1>
      <div className="card form">
        <label>
          {t("delivery.date")}
          <input type="date" value={delivered_on} onChange={(e) => setDate(e.target.value)} />
        </label>
        <label>
          {t("delivery.reference")}
          <input value={reference} onChange={(e) => setReference(e.target.value)} />
        </label>
        <label className="wide">
          {t("orders.comment")}
          <textarea value={comment} onChange={(e) => setComment(e.target.value)} />
        </label>
      </div>

      <datalist id="delivery-articles">
        {articles.data?.map((a) => <option key={a.id} value={a.article_no}>{a.name}</option>)}
      </datalist>

      {lines.map((l, i) => (
        <section key={i} className="card">
          <div className="form">
            <label className="wide">
              {t("material.article")}
              <input list="delivery-articles" value={l.articleNo} placeholder={t("material.articlePlaceholder")} onChange={(e) => pickArticle(i, e.target.value)} />
              {l.article && <small>{l.article.name}</small>}
            </label>
            <label>
              {t("delivery.quantity")}
              <input type="number" min={0} step="any" value={l.quantity} onChange={(e) => patch(i, { quantity: e.target.value })} />
            </label>
            <label>
              {t("delivery.unit")}
              <select value={l.unit} onChange={(e) => patch(i, { unit: e.target.value, allocations: {} })}>
                {(l.suggestions?.units ?? []).map((u) => <option key={u} value={u}>{u}</option>)}
              </select>
            </label>
            <label>
              {l.suggestions?.dual_lot ? t("delivery.lotFr") : t("delivery.lot")}
              <input value={l.lot_fr} onChange={(e) => patch(i, { lot_fr: e.target.value })} />
            </label>
            {l.suggestions?.dual_lot && (
              <label>
                {t("delivery.lotUa")}
                <input value={l.lot_ua} onChange={(e) => patch(i, { lot_ua: e.target.value })} />
              </label>
            )}
            <label>
              {t("delivery.expiry")}
              <input type="date" value={l.expiry_date} onChange={(e) => patch(i, { expiry_date: e.target.value })} />
            </label>
            <label>
              {t("delivery.bulk")}
              <input type="date" value={l.bulk_manufacture_date} onChange={(e) => patch(i, { bulk_manufacture_date: e.target.value })} />
            </label>
            <label>
              {t("delivery.location")}
              <input value={l.location} onChange={(e) => patch(i, { location: e.target.value })} />
            </label>
          </div>

          {l.article && (
            <>
              <h2>{t("delivery.allocation")}</h2>
              {(l.suggestions?.lines.length ?? 0) === 0 ? (
                <p className="muted">{t("delivery.noOpen")}</p>
              ) : (
                <>
                  <table>
                    <thead>
                      <tr>
                        <th>{t("orders.no")}</th>
                        <th>{t("studies.code")}</th>
                        <th>{t("orders.lot")}</th>
                        <th>{t("material.device")}</th>
                        <th>{t("orders.neededBy")}</th>
                        <th className="num">{t("delivery.open")}</th>
                        <th>{t("delivery.quantity")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {l.suggestions!.lines.map((s) => (
                        <tr key={s.order_line_id}>
                          <td>{s.order_no}</td>
                          <td>{s.study_code}</td>
                          <td>{s.plan_lot}{s.bound_lot && <small> ({t("delivery.boundLot")}: {s.bound_lot})</small>}</td>
                          <td>{s.device_type}</td>
                          <td>{s.needed_by}</td>
                          <td className="num">{s.open_quantity} {s.unit}</td>
                          <td>
                            <input
                              type="number" min={0} step="any" className="narrow" disabled={s.unit !== l.unit}
                              value={l.allocations[s.order_line_id] ?? ""}
                              onChange={(e) => patch(i, { allocations: { ...l.allocations, [s.order_line_id]: e.target.value } })}
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p><button onClick={() => fill(i)}>{t("delivery.fill")}</button></p>
                </>
              )}
            </>
          )}
          {lines.length > 1 && <button onClick={() => setLines(lines.filter((_, j) => j !== i))}>{t("common.remove")}</button>}
        </section>
      ))}

      {error && <p className="error">{error}</p>}
      <div className="toolbar">
        <button onClick={() => setLines([...lines, blank()])}>{t("delivery.addLine")}</button>
        <button onClick={book} disabled={lines.some((l) => !l.article || !Number(l.quantity))}>{t("delivery.book")}</button>
      </div>
    </>
  );
}
