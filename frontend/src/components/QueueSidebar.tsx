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
    <aside className="w-[340px] shrink-0 border-r border-zinc-800 bg-zinc-950 flex flex-col h-full">
      {/* Filter Pills */}
      <div className="p-3 border-b border-zinc-800 space-y-2">
        <div className="flex items-center justify-between text-[11px] text-zinc-400">
          <span className="uppercase tracking-wider font-semibold">
            Live Disruption Feed
          </span>
          <span className="font-mono text-zinc-500">{filtered.length} items</span>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {FILTERS.map((f) => {
            const active = filter === f.key;
            return (
              <button
                key={f.key}
                type="button"
                onClick={() => onFilterChange(f.key)}
                className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors ${
                  active
                    ? "bg-indigo-600 text-white"
                    : "bg-zinc-900 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200 border border-zinc-800"
                }`}
              >
                {f.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Scrollable Queue */}
      <div className="flex-1 overflow-y-auto divide-y divide-zinc-800/70">
        {filtered.length === 0 ? (
          <div className="p-6 text-center text-xs text-zinc-500">
            No alerts match this filter. Click{" "}
            <span className="text-indigo-400 font-medium">
              Simulate Incoming Chaos
            </span>{" "}
            to inject live events.
          </div>
        ) : (
          filtered.map((item) => {
            const isSelected = item.id === selectedId;
            const sevStyle =
              item.severity === "CRITICAL"
                ? "bg-rose-500/15 text-rose-300 border-rose-500/40"
                : item.severity === "MEDIUM"
                  ? "bg-amber-500/15 text-amber-300 border-amber-500/40"
                  : "bg-zinc-800 text-zinc-300 border-zinc-700";

            const routeStyle =
              item.routing_decision === "HITL_REVIEW"
                ? "text-amber-400"
                : item.routing_decision === "AUTO_LOGGED"
                  ? "text-emerald-400"
                  : "text-zinc-500";

            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelect(item.id)}
                className={`w-full text-left p-3.5 transition-colors border-l-2 ${
                  isSelected
                    ? "bg-zinc-900/90 border-l-indigo-500"
                    : "bg-transparent hover:bg-zinc-900/50 border-l-transparent"
                }`}
              >
                <div className="flex items-center justify-between gap-2 mb-1.5">
                  <span
                    className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider ${sevStyle}`}
                  >
                    {item.severity === "CRITICAL" ? (
                      <AlertOctagon className="w-3 h-3" />
                    ) : (
                      <ShieldAlert className="w-3 h-3" />
                    )}
                    {item.severity}
                  </span>

                  <span className={`text-[10px] font-mono font-semibold ${routeStyle}`}>
                    {item.routing_decision.replace("_", " ")}
                  </span>
                </div>

                <div className="flex items-baseline justify-between gap-2">
                  <div className="text-xs font-semibold text-zinc-100 truncate">
                    {item.resolved_supplier_name || "Unresolved Supplier"}
                  </div>
                  {item.status === "APPROVED" && (
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                  )}
                </div>

                <p className="mt-1 text-[11px] text-zinc-400 line-clamp-2 leading-snug">
                  {item.raw_text}
                </p>

                <div className="mt-2.5 flex items-center justify-between text-[11px] font-mono">
                  <span
                    className={
                      item.revenue_at_risk_usd >= 10000
                        ? "text-rose-400 font-semibold"
                        : "text-zinc-300"
                    }
                  >
                    {fmtUsd(item.revenue_at_risk_usd)} risk
                  </span>

                  <span className="inline-flex items-center gap-1 text-zinc-400">
                    <Clock className="w-3 h-3 text-zinc-500" />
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
