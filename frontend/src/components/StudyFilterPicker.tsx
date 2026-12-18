import { useId, useRef, useState } from "react";
import type { StudyFilterOption } from "../api";
import { useI18n } from "../i18n";

const labelOf = (study: StudyFilterOption) => [study.code, study.assay_code].filter(Boolean).join(" · ");

export default function StudyFilterPicker({ studies, value, disabled, onChange }: {
  studies: StudyFilterOption[];
  value: string;
  disabled: boolean;
  onChange: (studyId: string) => void;
}) {
  const { t } = useI18n();
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const firstOption = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const selected = studies.find((study) => String(study.id) === value);
  const terms = search.trim().toLocaleLowerCase().split(/\s+/);
  const matches = !search.trim() ? studies : studies.filter((study) => {
    const text = [study.code, study.assay_code, study.assay_name].join(" ").toLocaleLowerCase();
    return terms.every((term) => text.includes(term));
  });
  const expanded = open && !disabled;

  function close(restoreFocus: boolean) {
    setOpen(false);
    if (restoreFocus) trigger.current?.focus();
  }

  function choose(studyId: string) {
    onChange(studyId);
    close(true);
  }

  return (
    <div
      className="study-filter-picker"
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) close(false); }}
      onKeyDown={(e) => { if (expanded && e.key === "Escape") { e.preventDefault(); close(true); } }}
    >
      <label id={`${id}-label`} htmlFor={id}>{t("filter.studySearch")}</label>
      <button
        ref={trigger} id={id} type="button" className="study-filter-trigger"
        aria-labelledby={`${id}-label ${id}-value`} aria-expanded={expanded} aria-controls={`${id}-choices`}
        disabled={disabled}
        onClick={() => { setSearch(""); setOpen(!expanded); }}
      >
        <span id={`${id}-value`}>{selected ? labelOf(selected) : t("studies.any")}</span>
        <span aria-hidden="true">▾</span>
      </button>
      {expanded && (
        <div id={`${id}-choices`} className="study-filter-choices">
          <input
            type="search" autoFocus aria-label={t("filter.studyChoiceSearch")} placeholder={t("filter.studyChoiceSearch")}
            value={search} onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && search.trim() && matches.length === 1) {
                e.preventDefault();
                choose(String(matches[0].id));
              }
              if (e.key === "ArrowDown" && matches.length > 0) {
                e.preventDefault();
                firstOption.current?.focus();
              }
            }}
          />
          <ul>
            <li><button type="button" aria-pressed={value === ""} onClick={() => choose("")}>{t("studies.any")}</button></li>
            {matches.map((study, index) => (
              <li key={study.id}>
                <button type="button" ref={index === 0 ? firstOption : undefined} aria-pressed={study.id === selected?.id}
                  onClick={() => choose(String(study.id))}>{labelOf(study)}</button>
              </li>
            ))}
          </ul>
          {matches.length === 0 && <p role="status">{t("filter.noMatchingStudy")}</p>}
        </div>
      )}
    </div>
  );
}
