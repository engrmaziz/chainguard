import React from "react";
import { Plane, Ship, AlertTriangle, CheckCircle2 } from "lucide-react";
import type { BlastRadiusData } from "../types";

interface Props {
  blastRadius?: BlastRadiusData;
  selectedOptionId?: string;
  onSelectOption?: (optionId: string) => void;
}

const fmtUsd = (val: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(val);

export const BackupComparison: React.FC<Props> = ({
  blastRadius,
  selectedOptionId,
  onSelectOption,
}) => {
  if (!blastRadius || blastRadius.backup_options.length === 0) {
    return (
      <div className="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 text-xs text-zinc-400">
        No backup supplier routes available for this alert. Assign a valid ERP
        supplier below to recalculate mitigation economics.
      </div>
    );
  }

  // Pick top air and top sea options (plus any others up to 4)
  const options = blastRadius.backup_options.slice(0, 4);
  const topOptionId = options[0]?.option_id;

  return (
    <div className="overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-900/60">
      <table className="w-full text-left text-xs">
        <thead className="bg-zinc-900 text-zinc-400 border-b border-zinc-800 uppercase tracking-wider text-[10px]">
          <tr>
            <th className="py-2.5 px-3">Option / Supplier</th>
            <th className="py-2.5 px-3">Mode</th>
            <th className="py-2.5 px-3 text-right">Lead Time</th>
            <th className="py-2.5 px-3 text-right">Extra Freight</th>
            <th className="py-2.5 px-3 text-right">Unit Delta</th>
            <th className="py-2.5 px-3 text-right">Net Revenue Saved</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-800/70">
          {/* Primary Delayed Baseline Row */}
          <tr className="bg-rose-950/15 text-zinc-300">
            <td className="py-2.5 px-3 font-medium">
              <div className="flex items-center gap-2">
                <AlertTriangle className="w-3.5 h-3.5 text-rose-400 shrink-0" />
                <div>
                  <div>{blastRadius.supplier_name || "Primary Supplier"}</div>
                  <div className="text-[10px] text-rose-400 font-mono">
                    PRIMARY DELAYED ({blastRadius.supplier_erp_code || "N/A"})
                  </div>
                </div>
              </div>
            </td>
            <td className="py-2.5 px-3 text-rose-300 font-mono text-[11px]">
              ABSORB DELAY
            </td>
            <td className="py-2.5 px-3 text-right font-mono text-rose-300">
              +{blastRadius.delay_days}d delay
            </td>
            <td className="py-2.5 px-3 text-right font-mono text-zinc-400">$0</td>
            <td className="py-2.5 px-3 text-right font-mono text-zinc-400">$0</td>
            <td className="py-2.5 px-3 text-right font-mono font-semibold text-rose-400">
              -{fmtUsd(blastRadius.revenue_at_risk_usd)}
            </td>
          </tr>

          {options.map((opt) => {
            const isAir = opt.mode === "AIR_FREIGHT";
            const isRecommended = opt.option_id === topOptionId;
            const isSelected =
              selectedOptionId === opt.option_id ||
              (!selectedOptionId && isRecommended);

            return (
              <tr
                key={opt.option_id}
                onClick={() => onSelectOption?.(opt.option_id)}
                className={`cursor-pointer transition-colors ${
                  isSelected
                    ? "bg-emerald-950/25 hover:bg-emerald-950/35"
                    : "hover:bg-zinc-800/40"
                }`}
              >
                <td className="py-2.5 px-3">
                  <div className="flex items-center gap-2">
                    {isRecommended ? (
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                    ) : (
                      <span className="w-3.5 h-3.5 inline-block" />
                    )}
                    <div>
                      <div className="font-medium text-zinc-100 flex items-center gap-1.5">
                        {opt.backup_supplier_name}
                        {isRecommended && (
                          <span className="rounded bg-emerald-500/20 border border-emerald-500/40 px-1.5 py-0.5 text-[9px] font-semibold text-emerald-300 uppercase">
                            Top Ranked
                          </span>
                        )}
                      </div>
                      <div className="text-[10px] text-zinc-500 font-mono">
                        {opt.backup_erp_code} • {opt.country}
                      </div>
                    </div>
                  </div>
                </td>
                <td className="py-2.5 px-3">
                  <span
                    className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-mono ${
                      isAir
                        ? "bg-sky-500/15 text-sky-300 border border-sky-500/30"
                        : "bg-indigo-500/15 text-indigo-300 border border-indigo-500/30"
                    }`}
                  >
                    {isAir ? (
                      <Plane className="w-3 h-3" />
                    ) : (
                      <Ship className="w-3 h-3" />
                    )}
                    {isAir ? "AIR FREIGHT" : "SEA FREIGHT"}
                  </span>
                </td>
                <td className="py-2.5 px-3 text-right font-mono text-zinc-200">
                  {opt.lead_time_days}d
                </td>
                <td className="py-2.5 px-3 text-right font-mono text-zinc-300">
                  {fmtUsd(opt.freight_cost_usd)}
                </td>
                <td className="py-2.5 px-3 text-right font-mono text-zinc-400">
                  {fmtUsd(opt.unit_cost_delta_usd)} ({opt.unit_cost_delta_pct}%)
                </td>
                <td
                  className={`py-2.5 px-3 text-right font-mono font-semibold ${
                    opt.net_savings_usd >= 0
                      ? "text-emerald-400"
                      : "text-amber-400"
                  }`}
                >
                  {opt.net_savings_usd >= 0 ? "+" : ""}
                  {fmtUsd(opt.net_savings_usd)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};
