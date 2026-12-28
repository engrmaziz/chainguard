import React from "react";
import { Cpu, DollarSign, Gauge, Layers, ShieldCheck } from "lucide-react";
import type { MetricsResponse } from "../types";

interface Props {
  metrics: MetricsResponse | null;
}

const fmtUsd = (val: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(val);

export const MetricsTab: React.FC<Props> = ({ metrics }) => {
  if (!metrics) {
    return (
      <div className="p-8 text-sm text-zinc-400">Loading telemetry...</div>
    );
  }

  const ue = metrics.unit_economics;
  const costBarCg = Math.max(
    4,
    Math.round(
      (ue.chainguard_cost_per_10k_usd /
        Math.max(ue.naive_llm_cost_per_10k_usd, 1)) *
        100
    )
  );
  const latBarCg = Math.max(
    4,
    Math.round(
      (ue.chainguard_p50_latency_ms /
        Math.max(ue.naive_llm_p50_latency_ms, 1)) *
        100
    )
  );

  return (
    <div className="flex-1 overflow-y-auto p-6 space-y-6 bg-zinc-950">
      <div>
        <h2 className="text-lg font-semibold text-zinc-100">
          Eval &amp; Unit Economics Telemetry
        </h2>
        <p className="text-xs text-zinc-400 mt-0.5">
          Live CPU-local NLP offloading vs. Naive Frontier-LLM-Only baseline
          across active tenant alerts.
        </p>
      </div>

      {/* Live KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Total Processed</span>
            <Layers className="w-4 h-4 text-indigo-400" />
          </div>
          <div className="mt-2 text-2xl font-mono font-bold text-zinc-100">
            {metrics.total_processed}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500 font-mono">
            HITL: {metrics.routing_breakdown.HITL_REVIEW} • Auto:{" "}
            {metrics.routing_breakdown.AUTO_LOGGED} • FA:{" "}
            {metrics.routing_breakdown.FALSE_ALARM}
          </div>
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>P50 / P95 Latency</span>
            <Gauge className="w-4 h-4 text-cyan-400" />
          </div>
          <div className="mt-2 text-2xl font-mono font-bold text-zinc-100">
            {metrics.p50_latency_ms}ms{" "}
            <span className="text-sm text-zinc-500">
              / {metrics.p95_latency_ms}ms
            </span>
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            CPU-only GLiNER2.5 + pgvector RRF
          </div>
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>NLP-Only Offload %</span>
            <Cpu className="w-4 h-4 text-emerald-400" />
          </div>
          <div className="mt-2 text-2xl font-mono font-bold text-emerald-400">
            {metrics.nlp_offload_rate_pct}%
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            Resolved with zero LLM API calls
          </div>
        </div>

        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-4">
          <div className="flex items-center justify-between text-xs text-zinc-400">
            <span>Revenue Protected</span>
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
          </div>
          <div className="mt-2 text-2xl font-mono font-bold text-zinc-100">
            {fmtUsd(metrics.total_revenue_protected_usd)}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500 font-mono">
            Total Risk Detected: {fmtUsd(metrics.total_revenue_at_risk_usd)}
          </div>
        </div>
      </div>

      {/* Visual Bar Chart Comparisons */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Cost per 10,000 Alerts */}
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-zinc-200">
              <DollarSign className="w-4 h-4 text-emerald-400" />
              Cost per 10,000 Alerts (USD)
            </div>
            <span className="rounded bg-emerald-500/15 border border-emerald-500/30 px-2 py-0.5 text-[11px] font-mono text-emerald-300">
              {ue.cost_reduction_pct}% cheaper
            </span>
          </div>

          <div className="space-y-3">
            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-zinc-200 font-medium">
                  ChainGuard Hybrid (GLiNER + RRF + Conditional Gemini)
                </span>
                <span className="font-mono font-bold text-emerald-400">
                  ${ue.chainguard_cost_per_10k_usd.toFixed(2)}
                </span>
              </div>
              <div className="h-5 w-full rounded bg-zinc-950 border border-zinc-800 overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-emerald-600 to-emerald-400 rounded"
                  style={{ width: `${costBarCg}%` }}
                />
              </div>
            </div>

            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-zinc-400">
                  Naive Frontier-LLM-Only Baseline
                </span>
                <span className="font-mono font-bold text-rose-400">
                  ${ue.naive_llm_cost_per_10k_usd.toFixed(2)}
                </span>
              </div>
              <div className="h-5 w-full rounded bg-zinc-950 border border-zinc-800 overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-rose-700 to-rose-500 rounded"
                  style={{ width: "100%" }}
                />
              </div>
            </div>
          </div>
        </div>

        {/* P50 Latency Comparison */}
        <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-zinc-200">
              <Gauge className="w-4 h-4 text-cyan-400" />
              P50 End-to-End Latency (ms)
            </div>
            <span className="rounded bg-cyan-500/15 border border-cyan-500/30 px-2 py-0.5 text-[11px] font-mono text-cyan-300">
              {(
                ue.naive_llm_p50_latency_ms /
                Math.max(ue.chainguard_p50_latency_ms, 1)
              ).toFixed(1)}
              x faster
            </span>
          </div>

          <div className="space-y-3">
            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-zinc-200 font-medium">
                  ChainGuard Local CPU Pipeline
                </span>
                <span className="font-mono font-bold text-cyan-400">
                  {ue.chainguard_p50_latency_ms.toFixed(0)} ms
                </span>
              </div>
              <div className="h-5 w-full rounded bg-zinc-950 border border-zinc-800 overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-cyan-600 to-cyan-400 rounded"
                  style={{ width: `${latBarCg}%` }}
                />
              </div>
            </div>

            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-zinc-400">
                  Naive Frontier-LLM-Only Baseline
                </span>
                <span className="font-mono font-bold text-amber-400">
                  {ue.naive_llm_p50_latency_ms.toFixed(0)} ms
                </span>
              </div>
              <div className="h-5 w-full rounded bg-zinc-950 border border-zinc-800 overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-amber-700 to-amber-500 rounded"
                  style={{ width: "100%" }}
                />
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Latest Benchmark Rendered as Styled Dark-Mode HTML Table */}
      {metrics.latest_benchmark_md && (
        <BenchmarkTable markdown={metrics.latest_benchmark_md} />
      )}
    </div>
  );
};

function renderInlineMarkdown(text: string): React.ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="font-semibold text-zinc-100">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code
          key={idx}
          className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-[11px] text-indigo-300"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

const BenchmarkTable: React.FC<{ markdown: string }> = ({ markdown }) => {
  const lines = markdown
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

  const metaLine = lines.find((l) => l.startsWith("_") && l.endsWith("_"));
  const tableLines = lines.filter((l) => l.startsWith("|") && l.endsWith("|"));
  const bulletLines = lines.filter((l) => l.startsWith("- "));

  const parseRow = (line: string) =>
    line
      .slice(1, -1)
      .split("|")
      .map((cell) => cell.trim());

  const headers = tableLines.length > 0 ? parseRow(tableLines[0]) : [];
  const rows = tableLines
    .slice(1)
    .filter((l) => !/^\|[\s:|-]+\|$/.test(l))
    .map(parseRow);

  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/50 p-5 space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="text-xs font-semibold uppercase tracking-wider text-zinc-200">
          Automated 50-Case Golden Benchmark
        </div>
        {metaLine && (
          <div className="text-[11px] text-zinc-400">
            {renderInlineMarkdown(metaLine.slice(1, -1))}
          </div>
        )}
      </div>

      {headers.length > 0 && rows.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-950/70">
          <table className="w-full text-left text-xs">
            <thead className="bg-zinc-900 text-zinc-400 border-b border-zinc-800 uppercase text-[10px] tracking-wider">
              <tr>
                {headers.map((h, i) => (
                  <th
                    key={i}
                    className={`py-2.5 px-4 ${i > 0 ? "text-right" : ""}`}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {rows.map((cells, rIdx) => (
                <tr key={rIdx} className="hover:bg-zinc-900/60 transition-colors">
                  {cells.map((cell, cIdx) => (
                    <td
                      key={cIdx}
                      className={`py-2.5 px-4 ${
                        cIdx === 0
                          ? "text-zinc-200 font-medium"
                          : cIdx === 1
                            ? "text-right font-mono text-emerald-300"
                            : "text-right font-mono text-zinc-400"
                      }`}
                    >
                      {renderInlineMarkdown(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {bulletLines.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 pt-1">
          {bulletLines.map((b, idx) => (
            <div
              key={idx}
              className="rounded-md border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-[11px] text-zinc-300"
            >
              {renderInlineMarkdown(b.slice(2))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
