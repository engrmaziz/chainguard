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
    bg: "bg-indigo-500/20",
    border: "border-indigo-400/50",
    text: "text-indigo-200",
    tag: "SUPPLIER",
  },
  po_number: {
    bg: "bg-cyan-500/20",
    border: "border-cyan-400/50",
    text: "text-cyan-200",
    tag: "PO",
  },
  sku_code: {
    bg: "bg-teal-500/20",
    border: "border-teal-400/50",
    text: "text-teal-200",
    tag: "SKU",
  },
  delay_days: {
    bg: "bg-amber-500/20",
    border: "border-amber-400/50",
    text: "text-amber-200",
    tag: "DELAY",
  },
  disruption_type: {
    bg: "bg-rose-500/20",
    border: "border-rose-400/50",
    text: "text-rose-200",
    tag: "DISRUPTION",
  },
  location_port: {
    bg: "bg-violet-500/20",
    border: "border-violet-400/50",
    text: "text-violet-200",
    tag: "PORT/LOC",
  },
};

const DEFAULT_STYLE = {
  bg: "bg-zinc-700/40",
  border: "border-zinc-500/50",
  text: "text-zinc-200",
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
        className={`group relative inline-flex items-baseline gap-1 rounded border px-1 py-0.5 mx-0.5 font-mono text-[13px] cursor-help transition-colors ${style.bg} ${style.border} ${style.text}`}
      >
        <span>{text.slice(ent.start, ent.end)}</span>
        <span className="text-[9px] font-sans font-semibold uppercase tracking-wider opacity-75">
          {style.tag}
        </span>
        <span className="pointer-events-none absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 hidden group-hover:flex items-center gap-1.5 whitespace-nowrap rounded bg-zinc-900 border border-zinc-700 px-2 py-1 text-[11px] text-zinc-100 shadow-xl z-30">
          <span className="font-semibold text-zinc-300">{ent.label}</span>
          <span className="text-emerald-400 font-mono">{pct}%</span>
        </span>
      </span>
    );
    pos = ent.end;
  });

  if (pos < text.length) {
    segments.push(<span key="txt-tail">{text.slice(pos)}</span>);
  }

  return (
    <div className="space-y-2.5">
      <div className="rounded-lg bg-zinc-950/90 border border-zinc-800 p-4 text-sm leading-relaxed text-zinc-200 font-sans">
        {segments.length > 0 ? segments : text}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-zinc-400">
        <span className="uppercase tracking-wider text-zinc-500 font-semibold mr-1">
          GLiNER2.5 Spans:
        </span>
        {Object.entries(LABEL_STYLES).map(([key, st]) => (
          <span
            key={key}
            className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 ${st.bg} ${st.border} ${st.text}`}
          >
            {st.tag}
          </span>
        ))}
      </div>
    </div>
  );
};
