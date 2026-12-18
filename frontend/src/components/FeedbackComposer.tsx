import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { send } from "../api";
import { feedbackCategories, feedbackError, type FeedbackCategory, type FeedbackSummary } from "../feedback";
import { useI18n } from "../i18n";

const IMAGE_TYPES = ["image/png", "image/jpeg"];
const MAX_IMAGES = 3;
const MAX_BYTES = 5 * 1024 * 1024;
const MAX_TEXT = 6000;

type TextDraft = { id: number; type: "text"; text: string };
type ImageDraft = { id: number; type: "image"; file: File; url: string };
type DraftBlock = TextDraft | ImageDraft;
type Insertion = { id: number; offset: number };

function readImage(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

export default function FeedbackComposer({ suggestedArea, onClose, onCreated }: {
  suggestedArea: string;
  onClose: () => void;
  onCreated: () => void;
}) {
  const { t, tr } = useI18n();
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const editor = useRef<HTMLDivElement>(null);
  const urls = useRef(new Set<string>());
  const caret = useRef<Insertion | null>(null);
  const nextId = useRef(1);
  const [category, setCategory] = useState<FeedbackCategory | "">("");
  const [area, setArea] = useState(suggestedArea);
  const [reference, setReference] = useState("");
  const [blocks, setBlocks] = useState<DraftBlock[]>([{ id: 0, type: "text", text: "" }]);
  const [focusAfter, setFocusAfter] = useState<Insertion | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [created, setCreated] = useState<FeedbackSummary | null>(null);
  const imageCount = blocks.filter((block) => block.type === "image").length;
  const textBlocks = blocks.filter((block) => block.type === "text");
  const textLength = textBlocks.reduce((sum, block) => sum + block.text.length, 0);

  useEffect(() => {
    const element = dialog.current;
    const previews = urls.current;
    element?.showModal();
    return () => {
      element?.close();
      previews.forEach((url) => URL.revokeObjectURL(url));
      previews.clear();
    };
  }, []);

  useEffect(() => {
    if (!focusAfter) return;
    const input = editor.current?.querySelector<HTMLTextAreaElement>(`[data-block="${focusAfter.id}"]`);
    input?.focus();
    input?.setSelectionRange(focusAfter.offset, focusAfter.offset);
    caret.current = focusAfter;
  }, [focusAfter]);

  function insertImages(files: File[], insertion = caret.current) {
    if (files.length === 0 || pending) return;
    if (imageCount + files.length > MAX_IMAGES) {
      setError(t("feedback.error.too_many_images"));
      return;
    }
    if (files.some((file) => !IMAGE_TYPES.includes(file.type))) {
      setError(t("feedback.error.image_invalid"));
      return;
    }
    if (files.some((file) => file.size === 0 || file.size > MAX_BYTES)) {
      setError(t("feedback.error.image_too_large"));
      return;
    }

    const last = textBlocks[textBlocks.length - 1];
    const target = textBlocks.find((block) => block.id === insertion?.id) ?? last;
    const offset = target.id === insertion?.id ? insertion.offset : target.text.length;
    const inserted: DraftBlock[] = [{ ...target, text: target.text.slice(0, offset) }];
    let tail: TextDraft = target;
    for (const [index, file] of files.entries()) {
      const url = URL.createObjectURL(file);
      urls.current.add(url);
      inserted.push({ id: nextId.current++, type: "image", file, url });
      tail = { id: nextId.current++, type: "text", text: index === files.length - 1 ? target.text.slice(offset) : "" };
      inserted.push(tail);
    }
    setBlocks((current) => current.flatMap((block) => block.id === target.id ? inserted : [block]));
    setFocusAfter({ id: tail.id, offset: 0 });
    setError("");
  }

  function removeImage(index: number) {
    const image = blocks[index];
    const before = blocks[index - 1];
    const after = blocks[index + 1];
    if (image?.type !== "image" || before?.type !== "text" || after?.type !== "text") return;
    URL.revokeObjectURL(image.url);
    urls.current.delete(image.url);
    setBlocks([...blocks.slice(0, index - 1), { ...before, text: before.text + after.text }, ...blocks.slice(index + 2)]);
    setFocusAfter({ id: before.id, offset: before.text.length });
    setError("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending || !category) return;
    if (textLength > MAX_TEXT || !textBlocks.some((block) => block.text.trim())) {
      setError(t("feedback.error.description_invalid"));
      return;
    }
    setPending(true);
    setError("");
    try {
      const content = await Promise.all(blocks.map(async (block) => block.type === "text"
        ? { type: "text", text: block.text }
        : { type: "image", media_type: block.file.type, content: await readImage(block.file) }));
      const feedback = await send<FeedbackSummary>("POST", "/feedback", { category, area, reference, blocks: content });
      setCreated(feedback);
      onCreated();
    } catch (e) {
      setError(feedbackError(e, tr));
    } finally {
      setPending(false);
    }
  }

  return (
    <dialog
      ref={dialog} className="feedback-dialog" aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        if (!pending) onClose();
      }}
    >
      <h2 id={titleId}>{created ? t("feedback.received") : t("feedback.give")}</h2>
      {created ? (
        <>
          <p role="status">{t("feedback.receivedNumber")} <strong>{created.number}</strong></p>
          <div className="toolbar">
            <button type="button" onClick={onClose}>{t("feedback.close")}</button>
            <Link to={`/feedback/${created.id}`} onClick={onClose}>{t("feedback.openEntry")}</Link>
            <Link to="/feedback" onClick={onClose}>{t("feedback.mine")}</Link>
          </div>
        </>
      ) : (
        <form onSubmit={submit} className="form feedback-form">
          <label>
            {t("feedback.category")}
            <select required disabled={pending} value={category} onChange={(e) => setCategory(e.target.value as FeedbackCategory | "")}>
              <option value="">{t("studies.choose")}</option>
              {feedbackCategories.map((key) => <option key={key} value={key}>{t(`feedback.category.${key}`)}</option>)}
            </select>
          </label>
          <label>
            {t("feedback.area")}
            <input maxLength={100} disabled={pending} value={area} onChange={(e) => setArea(e.target.value)} />
          </label>
          <label className="wide">
            {t("feedback.reference")}
            <input maxLength={100} disabled={pending} value={reference} onChange={(e) => setReference(e.target.value)} />
          </label>
          <div className="wide">
            <label htmlFor={`${titleId}-description`}>{t("feedback.description")}</label>
            <p className="feedback-help" id={`${titleId}-help`}>
              {category === "bug" && <>{t("feedback.bugHint")}{" "}</>}{t("feedback.imageHint")}
            </p>
            <div
              className="feedback-editor" ref={editor}
              onDragOver={(e) => {
                if (e.dataTransfer.types.includes("Files")) {
                  e.preventDefault();
                  e.dataTransfer.dropEffect = pending ? "none" : "copy";
                }
              }}
              onDrop={(e) => {
                if (!e.dataTransfer.files.length) return;
                e.preventDefault();
                const target = e.target;
                const insertion = target instanceof HTMLTextAreaElement && target.dataset.block
                  ? { id: Number(target.dataset.block), offset: target === document.activeElement ? target.selectionStart : target.value.length }
                  : caret.current;
                insertImages(Array.from(e.dataTransfer.files), insertion);
              }}
            >
              {blocks.map((block, index) => {
                if (block.type === "image") {
                  return (
                    <figure className="feedback-image" key={block.id}>
                      <img src={block.url} alt={t("feedback.image")} />
                      <button type="button" disabled={pending} onClick={() => removeImage(index)}>{t("feedback.removeImage")}</button>
                    </figure>
                  );
                }
                return (
                  <textarea
                    key={block.id} data-block={block.id} disabled={pending}
                    id={index === 0 ? `${titleId}-description` : undefined}
                    aria-label={index === 0 ? undefined : t("feedback.continueDescription")}
                    aria-describedby={`${titleId}-help`}
                    placeholder={index === 0 ? t("feedback.descriptionPlaceholder") : undefined}
                    rows={Math.min(6, Math.max(index === 0 ? 3 : 1, block.text.split("\n").length))} value={block.text}
                    onChange={(e) => {
                      const { value, selectionStart } = e.target;
                      caret.current = { id: block.id, offset: selectionStart };
                      setBlocks((current) => current.map((item) => item.id === block.id ? { ...block, text: value } : item));
                    }}
                    onSelect={(e) => { caret.current = { id: block.id, offset: e.currentTarget.selectionStart }; }}
                    onFocus={(e) => { caret.current = { id: block.id, offset: e.currentTarget.selectionStart }; }}
                    onPaste={(e) => {
                      const clipboard = e.clipboardData;
                      const files = clipboard.files.length ? Array.from(clipboard.files)
                        : Array.from(clipboard.items).flatMap((item) => item.getAsFile() ?? []);
                      if (files.length === 0) return;
                      e.preventDefault();
                      insertImages(files, { id: block.id, offset: e.currentTarget.selectionStart });
                    }}
                  />
                );
              })}
            </div>
            <div className="feedback-attachment-actions">
              <button type="button" disabled={pending || imageCount >= MAX_IMAGES} onClick={() => fileInput.current?.click()}>{t("feedback.addImage")}</button>
              <input hidden ref={fileInput} type="file" accept={IMAGE_TYPES.join(",")} multiple
                onChange={(e) => {
                  const files = Array.from(e.target.files ?? []);
                  e.target.value = "";
                  insertImages(files);
                }} />
              <small>{imageCount}/{MAX_IMAGES} {t("feedback.images")}</small>
            </div>
          </div>
          {error && <p className="error wide" role="alert">{error}</p>}
          <div className="actions">
            <button type="submit" disabled={pending}>{t("feedback.send")}</button>
            <button type="button" disabled={pending} onClick={onClose}>{t("common.cancel")}</button>
            {!pending && <Link to="/feedback" onClick={onClose}>{t("feedback.mine")}</Link>}
          </div>
        </form>
      )}
    </dialog>
  );
}
