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
      <div className="flex-1 p-8 text-sm text-secondary font-mono">
        Loading telemetry...
      </div>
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
    <div className="flex-1 overflow-y-auto px-4 sm:px-8 py-6 space-y-6">
      <div className="max-w-6xl mx-auto space-y-6">
        <div>
          <span className="micro-label text-accent">
            Performance &amp; Economics
          </span>
          <h2 className="mt-1 font-display text-2xl font-bold text-primary">
            Eval &amp; Unit Economics Telemetry
          </h2>
          <p className="text-xs text-secondary mt-1">
            Live local NLP offloading vs. Naive Frontier-LLM-Only baseline
            across active tenant alerts.
          </p>
        </div>

        {/* Live KPI Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="rounded-xl border border-border-default bg-elevated/70 backdrop-blur-md p-4 hover:border-border-elevated transition-colors">
            <div className="flex items-center justify-between">
              <span className="micro-label text-secondary">Total Processed</span>
              <Layers className="w-4 h-4 text-accent" />
            </div>
            <div className="mt-2.5 text-2xl font-mono font-bold text-primary">
              {metrics.total_processed}
            </div>
            <div className="mt-1.5 text-[11px] text-secondary font-mono">
              HITL: {metrics.routing_breakdown.HITL_REVIEW} • Auto:{" "}
              {metrics.routing_breakdown.AUTO_LOGGED} • FA:{" "}
              {metrics.routing_breakdown.FALSE_ALARM}
            </div>
          </div>

          <div className="rounded-xl border border-border-default bg-elevated/70 backdrop-blur-md p-4 hover:border-border-elevated transition-colors">
            <div className="flex items-center justify-between">
              <span className="micro-label text-secondary">
                P50 / P95 Latency
              </span>
              <Gauge className="w-4 h-4 text-accent" />
            </div>
            <div className="mt-2.5 text-2xl font-mono font-bold text-primary">
              {metrics.p50_latency_ms}ms{" "}
              <span className="text-sm text-secondary font-normal">
                / {metrics.p95_latency_ms}ms
              </span>
            </div>
            <div className="mt-1.5 text-[11px] text-secondary">
              Local NLP + pg_trgm / pgvector RRF
            </div>
          </div>

          <div className="rounded-xl border border-border-default bg-elevated/70 backdrop-blur-md p-4 hover:border-border-elevated transition-colors">
            <div className="flex items-center justify-between">
              <span className="micro-label text-secondary">
                NLP-Only Offload
              </span>
              <Cpu className="w-4 h-4 text-accent" />
            </div>
            <div className="mt-2.5 text-2xl font-mono font-bold text-accent">
              {metrics.nlp_offload_rate_pct}%
            </div>
            <div className="mt-1.5 text-[11px] text-secondary">
              Resolved with zero LLM API calls
            </div>
          </div>

          <div className="rounded-xl border border-border-default bg-elevated/70 backdrop-blur-md p-4 hover:border-border-elevated transition-colors">
            <div className="flex items-center justify-between">
              <span className="micro-label text-secondary">
                Revenue Protected
              </span>
              <ShieldCheck className="w-4 h-4 text-gold" />
            </div>
            <div className="mt-2.5 text-2xl font-mono font-bold text-gold">
              {fmtUsd(metrics.total_revenue_protected_usd)}
            </div>
            <div className="mt-1.5 text-[11px] text-secondary font-mono">
              Risk Detected: {fmtUsd(metrics.total_revenue_at_risk_usd)}
            </div>
          </div>
        </div>

        {/* Visual Bar Chart Comparisons */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {/* Cost per 10,000 Alerts */}
          <div className="rounded-2xl border border-border-default bg-elevated/70 backdrop-blur-md p-5 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 micro-label text-primary">
                <DollarSign className="w-4 h-4 text-accent" />
                Cost per 10,000 Alerts (USD)
              </div>
              <span className="rounded-full bg-[#2ee6d6]/12 border border-[#2ee6d6]/35 px-2.5 py-0.5 text-[10.5px] font-mono text-accent">
                {ue.cost_reduction_pct}% cheaper
              </span>
            </div>

            <div className="space-y-3.5">
              <div>
                <div className="flex justify-between text-xs mb-1.5">
                  <span className="text-primary font-medium">
                    ChainGuard Hybrid Pipeline
                  </span>
                  <span className="font-mono font-bold text-accent">
                    ${ue.chainguard_cost_per_10k_usd.toFixed(2)}
                  </span>
                </div>
                <div className="h-4 w-full rounded-full bg-base border border-border-default overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-[#0e8f86] to-[#2ee6d6] rounded-full"
                    style={{ width: `${costBarCg}%` }}
                  />
                </div>
              </div>

              <div>
                <div className="flex justify-between text-xs mb-1.5">
                  <span className="text-secondary">
                    Naive Frontier-LLM-Only Baseline
                  </span>
                  <span className="font-mono font-bold text-rose-300">
                    ${ue.naive_llm_cost_per_10k_usd.toFixed(2)}
                  </span>
                </div>
                <div className="h-4 w-full rounded-full bg-base border border-border-default overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-rose-700 to-rose-400 rounded-full"
                    style={{ width: "100%" }}
                  />
                </div>
              </div>
            </div>
          </div>

          {/* P50 Latency Comparison */}
          <div className="rounded-2xl border border-border-default bg-elevated/70 backdrop-blur-md p-5 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 micro-label text-primary">
                <Gauge className="w-4 h-4 text-gold" />
                P50 End-to-End Latency (ms)
              </div>
              <span className="rounded-full bg-[#e8b86d]/14 border border-[#e8b86d]/40 px-2.5 py-0.5 text-[10.5px] font-mono text-gold">
                {(
                  ue.naive_llm_p50_latency_ms /
                  Math.max(ue.chainguard_p50_latency_ms, 1)
                ).toFixed(1)}
                x faster
              </span>
            </div>

            <div className="space-y-3.5">
              <div>
                <div className="flex justify-between text-xs mb-1.5">
                  <span className="text-primary font-medium">
                    ChainGuard Local Pipeline
                  </span>
                  <span className="font-mono font-bold text-accent">
                    {ue.chainguard_p50_latency_ms.toFixed(0)} ms
                  </span>
                </div>
                <div className="h-4 w-full rounded-full bg-base border border-border-default overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-[#0e8f86] to-[#2ee6d6] rounded-full"
                    style={{ width: `${latBarCg}%` }}
                  />
                </div>
              </div>

              <div>
                <div className="flex justify-between text-xs mb-1.5">
                  <span className="text-secondary">
                    Naive Frontier-LLM-Only Baseline
                  </span>
                  <span className="font-mono font-bold text-gold">
                    {ue.naive_llm_p50_latency_ms.toFixed(0)} ms
                  </span>
                </div>
                <div className="h-4 w-full rounded-full bg-base border border-border-default overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-[#b8860b] to-[#e8b86d] rounded-full"
                    style={{ width: "100%" }}
                  />
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Latest Benchmark Rendered as Styled maziz.me HTML Table */}
        {metrics.latest_benchmark_md && (
          <BenchmarkTable markdown={metrics.latest_benchmark_md} />
        )}
      </div>
    </div>
  );
};

function renderInlineMarkdown(text: string): React.ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <strong key={idx} className="font-semibold text-primary">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code
          key={idx}
          className="rounded-md bg-base border border-border-default px-1.5 py-0.5 font-mono text-[11px] text-accent"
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
    <div className="relative overflow-hidden rounded-2xl border border-accent/25 bg-elevated/70 backdrop-blur-xl p-5 hud-corners space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="micro-label text-accent">
          Automated 50-Case Golden Benchmark
        </div>
        {metaLine && (
          <div className="text-[11px] text-secondary">
            {renderInlineMarkdown(metaLine.slice(1, -1))}
          </div>
        )}
      </div>

      {headers.length > 0 && rows.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-border-default bg-base/75">
          <table className="w-full text-left text-xs">
            <thead className="bg-elevated/80 text-secondary border-b border-border-default font-mono uppercase text-[10px] tracking-[0.14em]">
              <tr>
                {headers.map((h, i) => (
                  <th
                    key={i}
                    className={`py-3 px-4 ${i > 0 ? "text-right" : ""}`}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border-default/60">
              {rows.map((cells, rIdx) => (
                <tr
                  key={rIdx}
                  className="hover:bg-white/[0.025] transition-colors"
                >
                  {cells.map((cell, cIdx) => (
                    <td
                      key={cIdx}
                      className={`py-3 px-4 ${
                        cIdx === 0
                          ? "text-primary font-medium"
                          : cIdx === 1
                            ? "text-right font-mono text-accent"
                            : "text-right font-mono text-secondary"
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
              className="rounded-xl border border-border-default bg-base/65 px-3.5 py-2.5 text-[11px] text-secondary"
            >
              {renderInlineMarkdown(b.slice(2))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
