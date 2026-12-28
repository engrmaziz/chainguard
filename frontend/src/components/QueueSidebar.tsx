import React from "react";
import { AlertOctagon, Clock, CheckCircle2, ShieldAlert } from "lucide-react";
import type { DisruptionEvent, RoutingDecision } from "../types";

export type QueueFilter = "ALL" | RoutingDecision;

interface Props {
  incidents: DisruptionEvent[];
  selectedId: string | null;
  filter: QueueFilter;
  onFilterChange: (f: QueueFilter) => void;
  onSelect: (id: string) => void;
}

const fmtUsd = (val: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(val);

const FILTERS: { key: QueueFilter; label: string }[] = [
  { key: "ALL", label: "All" },
  { key: "HITL_REVIEW", label: "HITL Review" },
  { key: "AUTO_LOGGED", label: "Auto-Logged" },
  { key: "FALSE_ALARM", label: "False Alarm" },
];

export const QueueSidebar: React.FC<Props> = ({
  incidents,
  selectedId,
  filter,
  onFilterChange,
  onSelect,
}) => {
  const filtered = incidents
    .filter((i) => (filter === "ALL" ? true : i.routing_decision === filter))
    .sort((a, b) => b.revenue_at_risk_usd - a.revenue_at_risk_usd);

  return (
    <aside className="w-full lg:w-[356px] shrink-0 min-h-0 border-b lg:border-b-0 lg:border-r border-border-default bg-elevated/45 backdrop-blur-md flex flex-col overflow-hidden max-h-[38vh] lg:max-h-none lg:h-full">
      {/* Filter Header */}
      <div className="shrink-0 p-3.5 border-b border-border-default space-y-2.5">
        <div className="flex items-center justify-between">
          <span className="micro-label text-accent">Live Disruption Feed</span>
          <span className="font-mono text-[11px] text-secondary">
            {filtered.length} alerts
          </span>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {FILTERS.map((f) => {
            const active = filter === f.key;
            return (
              <button
                key={f.key}
                type="button"
                onClick={() => onFilterChange(f.key)}
                className={`rounded-full px-3 py-1 font-mono text-[10px] uppercase tracking-[0.12em] transition-all ${
                  active
                    ? "bg-accent/15 text-accent border border-accent/45 shadow-accent-glow"
                    : "bg-base/60 text-secondary hover:text-primary border border-border-default hover:border-border-elevated"
                }`}
              >
                {f.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Independently Scrollable Queue */}
      <div className="min-h-0 flex-1 overflow-y-auto divide-y divide-border-default/60">
        {filtered.length === 0 ? (
          <div className="p-6 text-center text-xs text-secondary">
            No alerts match this filter. Click{" "}
            <span className="text-gold font-semibold">
              Simulate Incoming Chaos
            </span>{" "}
            to inject live events.
          </div>
        ) : (
          filtered.map((item) => {
            const isSelected = item.id === selectedId;
            const sevStyle =
              item.severity === "CRITICAL"
                ? "bg-rose-500/15 text-rose-300 border-rose-400/40"
                : item.severity === "MEDIUM"
                  ? "bg-[#e8b86d]/15 text-gold border-[#e8b86d]/40"
                  : "bg-[#2ee6d6]/10 text-accent border-[#2ee6d6]/30";

            const routeStyle =
              item.routing_decision === "HITL_REVIEW"
                ? "text-gold"
                : item.routing_decision === "AUTO_LOGGED"
                  ? "text-accent"
                  : "text-secondary";

            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelect(item.id)}
                className={`w-full text-left p-4 transition-all border-l-2 ${
                  isSelected
                    ? "bg-[#2ee6d6]/[0.07] border-l-accent"
                    : "bg-transparent hover:bg-white/[0.025] border-l-transparent"
                }`}
              >
                <div className="flex items-center justify-between gap-2 mb-2">
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[9.5px] font-semibold uppercase tracking-[0.14em] ${sevStyle}`}
                  >
                    {item.severity === "CRITICAL" ? (
                      <AlertOctagon className="w-3 h-3" />
                    ) : (
                      <ShieldAlert className="w-3 h-3" />
                    )}
                    {item.severity}
                  </span>

                  <span
                    className={`font-mono text-[10px] uppercase tracking-[0.12em] font-semibold ${routeStyle}`}
                  >
                    {item.routing_decision.replace("_", " ")}
                  </span>
                </div>

                <div className="flex items-baseline justify-between gap-2">
                  <div className="text-xs font-semibold text-primary truncate">
                    {item.resolved_supplier_name || "Unresolved Supplier"}
                  </div>
                  {item.status === "APPROVED" && (
                    <CheckCircle2 className="w-3.5 h-3.5 text-accent shrink-0" />
                  )}
                </div>

                <p className="mt-1.5 text-[11.5px] text-secondary line-clamp-2 leading-relaxed">
                  {item.raw_text}
                </p>

                <div className="mt-3 flex items-center justify-between text-[11px] font-mono">
                  <span
                    className={
                      item.revenue_at_risk_usd >= 10000
                        ? "text-rose-300 font-semibold"
                        : "text-primary/85"
                    }
                  >
                    {fmtUsd(item.revenue_at_risk_usd)} risk
                  </span>

                  <span className="inline-flex items-center gap-1 text-secondary">
                    <Clock className="w-3 h-3 text-accent/70" />
                    {item.days_to_stockout !== null
                      ? `${item.days_to_stockout.toFixed(1)}d stockout`
                      : "No stockout"}
                  </span>
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
};
