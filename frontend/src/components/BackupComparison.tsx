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
      <div className="rounded-xl border border-border-default bg-elevated/60 p-4 text-xs text-secondary">
        No backup supplier routes available for this alert. Override the ERP
        supplier in the action bar to recalculate mitigation economics.
      </div>
    );
  }

  const options = blastRadius.backup_options.slice(0, 4);
  const topOptionId = options[0]?.option_id;

  return (
    <div className="overflow-x-auto rounded-xl border border-border-default bg-elevated/70 backdrop-blur-md">
      <table className="w-full text-left text-xs">
        <thead className="bg-base/70 text-secondary border-b border-border-default font-mono uppercase tracking-[0.14em] text-[10px]">
          <tr>
            <th className="py-3 px-4">Option / Supplier</th>
            <th className="py-3 px-3">Mode</th>
            <th className="py-3 px-3 text-right">Lead Time</th>
            <th className="py-3 px-3 text-right">Extra Freight</th>
            <th className="py-3 px-3 text-right">Unit Delta</th>
            <th className="py-3 px-4 text-right">Net Revenue Saved</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border-default/60">
          {/* Primary Delayed Baseline Row */}
          <tr className="bg-rose-950/20 text-primary">
            <td className="py-3 px-4 font-medium">
              <div className="flex items-center gap-2.5">
                <AlertTriangle className="w-3.5 h-3.5 text-rose-400 shrink-0" />
                <div>
                  <div className="text-primary">
                    {blastRadius.supplier_name || "Primary Supplier"}
                  </div>
                  <div className="text-[10px] text-rose-300/90 font-mono uppercase tracking-wider">
                    PRIMARY DELAYED ({blastRadius.supplier_erp_code || "N/A"})
                  </div>
                </div>
              </div>
            </td>
            <td className="py-3 px-3 text-rose-300 font-mono text-[10.5px] uppercase tracking-wider">
              ABSORB DELAY
            </td>
            <td className="py-3 px-3 text-right font-mono text-rose-300">
              +{blastRadius.delay_days}d delay
            </td>
            <td className="py-3 px-3 text-right font-mono text-secondary">$0</td>
            <td className="py-3 px-3 text-right font-mono text-secondary">$0</td>
            <td className="py-3 px-4 text-right font-mono font-semibold text-rose-400">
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
                    ? "bg-[#2ee6d6]/[0.07] hover:bg-[#2ee6d6]/[0.11]"
                    : "hover:bg-white/[0.025]"
                }`}
              >
                <td className="py-3 px-4">
                  <div className="flex items-center gap-2.5">
                    {isRecommended ? (
                      <CheckCircle2 className="w-3.5 h-3.5 text-accent shrink-0" />
                    ) : (
                      <span className="w-3.5 h-3.5 inline-block shrink-0" />
                    )}
                    <div>
                      <div className="font-medium text-primary flex items-center gap-2 flex-wrap">
                        {opt.backup_supplier_name}
                        {isRecommended && (
                          <span className="rounded-full bg-[#2ee6d6]/15 border border-[#2ee6d6]/40 px-2 py-0.5 text-[9px] font-mono font-semibold text-accent uppercase tracking-[0.12em]">
                            Top Ranked
                          </span>
                        )}
                      </div>
                      <div className="text-[10px] text-secondary font-mono">
                        {opt.backup_erp_code} • {opt.country}
                      </div>
                    </div>
                  </div>
                </td>
                <td className="py-3 px-3">
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-mono tracking-wider ${
                      isAir
                        ? "bg-[#2ee6d6]/12 text-accent border border-[#2ee6d6]/30"
                        : "bg-[#e8b86d]/12 text-gold border border-[#e8b86d]/30"
                    }`}
                  >
                    {isAir ? (
                      <Plane className="w-3 h-3" />
                    ) : (
                      <Ship className="w-3 h-3" />
                    )}
                    {isAir ? "AIR" : "SEA"}
                  </span>
                </td>
                <td className="py-3 px-3 text-right font-mono text-primary">
                  {opt.lead_time_days}d
                </td>
                <td className="py-3 px-3 text-right font-mono text-primary/90">
                  {fmtUsd(opt.freight_cost_usd)}
                </td>
                <td className="py-3 px-3 text-right font-mono text-secondary">
                  {fmtUsd(opt.unit_cost_delta_usd)} ({opt.unit_cost_delta_pct}%)
                </td>
                <td
                  className={`py-3 px-4 text-right font-mono font-semibold ${
                    opt.net_savings_usd >= 0 ? "text-accent" : "text-gold"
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
