import type { ReactNode } from "react";

export default function StudySection({ id, title, summary, open, onToggle, children }: {
  id: string;
  title: string;
  summary?: string;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}) {
  return (
    <section className="study-section" aria-labelledby={`${id}-toggle`}>
      <h2>
        <button id={`${id}-toggle`} className="study-section-toggle" type="button" aria-expanded={open} aria-controls={id} onClick={onToggle}>
          <span className="study-section-chevron" aria-hidden="true">›</span>
          <span>{title}</span>
          {summary && <span className="study-section-summary">{summary}</span>}
        </button>
      </h2>
      <div id={id} className="study-section-content" hidden={!open}>
        {children}
      </div>
    </section>
  );
}
