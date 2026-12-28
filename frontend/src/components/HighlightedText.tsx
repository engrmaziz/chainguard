import React from "react";
import type { ExtractedEntity } from "../types";

interface Props {
  text: string;
  entities: ExtractedEntity[];
}

const LABEL_STYLES: Record<
  string,
  { bg: string; border: string; text: string; tag: string }
> = {
  supplier_name: {
    bg: "bg-[#2ee6d6]/12",
    border: "border-[#2ee6d6]/40",
    text: "text-[#7afff3]",
    tag: "SUPPLIER",
  },
  po_number: {
    bg: "bg-sky-400/12",
    border: "border-sky-400/40",
    text: "text-sky-200",
    tag: "PO",
  },
  sku_code: {
    bg: "bg-teal-400/12",
    border: "border-teal-400/40",
    text: "text-teal-200",
    tag: "SKU",
  },
  delay_days: {
    bg: "bg-[#e8b86d]/14",
    border: "border-[#e8b86d]/45",
    text: "text-[#f3cc8a]",
    tag: "DELAY",
  },
  disruption_type: {
    bg: "bg-rose-500/14",
    border: "border-rose-400/45",
    text: "text-rose-200",
    tag: "DISRUPTION",
  },
  location_port: {
    bg: "bg-blue-400/12",
    border: "border-blue-400/35",
    text: "text-blue-200",
    tag: "PORT",
  },
};

const DEFAULT_STYLE = {
  bg: "bg-elevated",
  border: "border-border-elevated",
  text: "text-primary",
  tag: "ENTITY",
};

export const HighlightedText: React.FC<Props> = ({ text, entities }) => {
  const validSpans = [...entities]
    .filter((e) => e.start >= 0 && e.end > e.start && e.end <= text.length)
    .sort((a, b) => a.start - b.start);

  const nonOverlapping: ExtractedEntity[] = [];
  let cursor = 0;
  for (const span of validSpans) {
    if (span.start >= cursor) {
      nonOverlapping.push(span);
      cursor = span.end;
    }
  }

  const segments: React.ReactNode[] = [];
  let pos = 0;

  nonOverlapping.forEach((ent, idx) => {
    if (ent.start > pos) {
      segments.push(
        <span key={`txt-${idx}`}>{text.slice(pos, ent.start)}</span>
      );
    }
    const style = LABEL_STYLES[ent.label] || DEFAULT_STYLE;
    const pct = Math.round(ent.score * 100);
    segments.push(
      <span
        key={`ent-${idx}`}
        title={`${ent.label} • Confidence: ${pct}%`}
        className={`group relative inline-flex items-baseline gap-1.5 rounded-md border px-1.5 py-0.5 mx-0.5 font-mono text-[12.5px] cursor-help transition-colors ${style.bg} ${style.border} ${style.text}`}
      >
        <span>{text.slice(ent.start, ent.end)}</span>
        <span className="text-[9px] font-mono font-semibold uppercase tracking-[0.14em] opacity-80">
          {style.tag}
        </span>
        <span className="pointer-events-none absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 hidden group-hover:flex items-center gap-2 whitespace-nowrap rounded-full glass-panel px-3 py-1 text-[11px] text-primary shadow-glass z-30">
          <span className="font-mono uppercase tracking-wider text-secondary">
            {ent.label}
          </span>
          <span className="text-accent font-mono font-semibold">{pct}%</span>
        </span>
      </span>
    );
    pos = ent.end;
  });

  if (pos < text.length) {
    segments.push(<span key="txt-tail">{text.slice(pos)}</span>);
  }

  return (
    <div className="space-y-3">
      <div className="rounded-xl border border-border-default bg-base/80 p-4 text-sm leading-relaxed text-primary font-sans">
        {segments.length > 0 ? segments : text}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[10px] text-secondary">
        <span className="micro-label text-secondary mr-1">Extracted Spans:</span>
        {Object.entries(LABEL_STYLES).map(([key, st]) => (
          <span
            key={key}
            className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono tracking-[0.12em] ${st.bg} ${st.border} ${st.text}`}
          >
            {st.tag}
          </span>
        ))}
      </div>
    </div>
  );
};
