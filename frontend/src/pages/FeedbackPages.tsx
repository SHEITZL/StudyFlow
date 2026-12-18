import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { send } from "../api";
import { useMe } from "../auth";
import { feedbackCategories, feedbackError, feedbackStatuses, type FeedbackDetail, type FeedbackStatus, type FeedbackSummary } from "../feedback";
import { useI18n } from "../i18n";
import { useFetch } from "../useFetch";

export function FeedbackPage({ onNew, revision }: { onNew: () => void; revision: number }) {
  const { t } = useI18n();
  const isAdmin = useMe().user.role === "admin";
  const [scope, setScope] = useState<"mine" | "all">("mine");
  const [category, setCategory] = useState("");
  const [status, setStatus] = useState("");
  const query = new URLSearchParams({ scope, revision: String(revision) });
  if (category) query.set("category", category);
  if (status) query.set("status", status);
  const path = `/feedback?${query}`;
  const { data, dataPath, error, reload } = useFetch<FeedbackSummary[]>(path);
  const entries = dataPath === path ? data : null;

  return (
    <>
      <h1>{t(scope === "mine" ? "feedback.mine" : "feedback.all")}</h1>
      <div className="toolbar">
        <button type="button" onClick={onNew}>{t("feedback.give")}</button>
      </div>
      <div className="card form">
        {isAdmin && (
          <label>
            {t("feedback.scope")}
            <select value={scope} onChange={(e) => setScope(e.target.value === "all" ? "all" : "mine")}>
              <option value="mine">{t("feedback.mine")}</option>
              <option value="all">{t("feedback.all")}</option>
            </select>
          </label>
        )}
        <label>
          {t("feedback.category")}
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">{t("studies.any")}</option>
            {feedbackCategories.map((key) => <option key={key} value={key}>{t(`feedback.category.${key}`)}</option>)}
          </select>
        </label>
        <label>
          {t("common.status")}
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">{t("studies.any")}</option>
            {feedbackStatuses.map((key) => <option key={key} value={key}>{t(`feedback.status.${key}`)}</option>)}
          </select>
        </label>
      </div>
      {error && <p role="alert" className="error">{t("feedback.error.request")}{" "}
        <button type="button" onClick={reload}>{t("filter.retryOptions")}</button></p>}
      {!entries && !error && <p>{t("common.loading")}</p>}
      {entries?.length === 0 && <p>{t("feedback.empty")}</p>}
      {!!entries?.length && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">{t("feedback.number")}</th>
                <th scope="col">{t("feedback.description")}</th>
                <th scope="col">{t("feedback.category")}</th>
                <th scope="col">{t("common.status")}</th>
                <th scope="col">{t("feedback.area")}</th>
                {scope === "all" && <th scope="col">{t("feedback.author")}</th>}
                <th scope="col">{t("feedback.updated")}</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <td><Link to={`/feedback/${entry.id}`}>{entry.number}</Link></td>
                  <td>{entry.summary}</td>
                  <td>{t(`feedback.category.${entry.category}`)}</td>
                  <td>{t(`feedback.status.${entry.status}`)}</td>
                  <td>{entry.area || "–"}</td>
                  {scope === "all" && <td>{entry.author}</td>}
                  <td>{new Date(entry.updated_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

export function FeedbackEntryPage() {
  const { id } = useParams();
  return <FeedbackEntry key={id} id={id!} />;
}

function FeedbackEntry({ id }: { id: string }) {
  const { t, tr } = useI18n();
  const isAdmin = useMe().user.role === "admin";
  const path = `/feedback/${id}`;
  const { data, error } = useFetch<FeedbackDetail>(path);
  const [updated, setUpdated] = useState<FeedbackDetail | null>(null);
  const [status, setStatus] = useState<FeedbackStatus | null>(null);
  const [comment, setComment] = useState("");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const entry = updated ?? data;

  async function save(change: "status" | "comment", event: FormEvent) {
    event.preventDefault();
    if (pending) return;
    setPending(true);
    setMessage(null);
    try {
      const saved = change === "status"
        ? await send<FeedbackDetail>("PATCH", `${path}/status`, { status })
        : await send<FeedbackDetail>("POST", `${path}/comments`, { text: comment });
      setUpdated(saved);
      if (change === "status") setStatus(null);
      else setComment("");
      setMessage({ ok: true, text: t("feedback.saved") });
    } catch (e) {
      setMessage({ ok: false, text: feedbackError(e, tr) });
    } finally {
      setPending(false);
    }
  }

  return (
    <>
      <p><Link to="/feedback">{t("feedback.mine")}</Link></p>
      {error && <p className="error" role="alert">{t("feedback.error.not_found")}</p>}
      {!entry && !error && <p>{t("common.loading")}</p>}
      {entry && (
        <>
          <h1>{entry.number} <small>{t(`feedback.category.${entry.category}`)} · {t(`feedback.status.${entry.status}`)}</small></h1>
          <section className="card">
            <p className="feedback-meta">
              {entry.author} · {new Date(entry.created_at).toLocaleString()}
              {entry.area && ` · ${entry.area}`}{entry.reference && ` · ${entry.reference}`}
            </p>
            <h2>{t("feedback.description")}</h2>
            {entry.blocks.map((block, index) => {
              if (block.type === "text") return <p className="feedback-text" key={index}>{block.text}</p>;
              const src = `/api${path}/images/${block.position}`;
              return (
                <figure className="feedback-image" key={index}>
                  <a href={src} target="_blank" rel="noopener" title={t("feedback.enlargeImage")}>
                    <img src={src} alt={`${t("feedback.enlargeImage")} ${block.position}`} loading="lazy" />
                  </a>
                </figure>
              );
            })}
          </section>
          {isAdmin && (
            <form className="card form" onSubmit={(e) => save("status", e)}>
              <label>
                {t("common.status")}
                <select disabled={pending} value={status ?? entry.status} onChange={(e) => setStatus(e.target.value as FeedbackStatus)}>
                  {feedbackStatuses.map((key) => <option key={key} value={key}>{t(`feedback.status.${key}`)}</option>)}
                </select>
              </label>
              <div className="actions">
                <button disabled={pending || !status || status === entry.status}>{t("feedback.saveStatus")}</button>
              </div>
            </form>
          )}
          {message && <p role={message.ok ? "status" : "alert"} className={message.ok ? undefined : "error"}>{message.text}</p>}
          <section className="card">
            <h2>{t("feedback.comments")}</h2>
            {entry.comments.length === 0 && <p className="feedback-meta">{t("feedback.noComments")}</p>}
            {entry.comments.map((item) => (
              <div key={item.id} className="feedback-comment">
                <small>{item.author} · {new Date(item.created_at).toLocaleString()}</small>
                <p className="feedback-text">{item.text}</p>
              </div>
            ))}
            {isAdmin && (
              <form className="form" onSubmit={(e) => save("comment", e)}>
                <label className="wide">
                  {t("feedback.addComment")}
                  <textarea maxLength={3000} disabled={pending} value={comment} onChange={(e) => setComment(e.target.value)} />
                </label>
                <div className="actions">
                  <button disabled={pending || !comment.trim()}>{t("feedback.sendComment")}</button>
                </div>
              </form>
            )}
          </section>
        </>
      )}
    </>
  );
}
