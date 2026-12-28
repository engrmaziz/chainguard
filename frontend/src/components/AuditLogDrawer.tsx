import React from "react";
import { Bot, User, ScrollText } from "lucide-react";
import type { AuditLogEntry } from "../types";

interface Props {
  logs: AuditLogEntry[];
  onSelectEvent?: (eventId: string) => void;
}

const ACTION_COLORS: Record<string, string> = {
  INGESTED: "bg-base text-secondary border-border-default",
  AUTO_LOGGED: "bg-[#2ee6d6]/12 text-accent border-[#2ee6d6]/35",
  ROUTED_HITL: "bg-[#e8b86d]/14 text-gold border-[#e8b86d]/40",
  APPROVED: "bg-[#2ee6d6]/18 text-[#7afff3] border-[#2ee6d6]/45",
  EDITED_MAPPING: "bg-sky-400/12 text-sky-200 border-sky-400/35",
  DISMISSED: "bg-rose-500/14 text-rose-300 border-rose-400/35",
};

export const AuditLogDrawer: React.FC<Props> = ({ logs, onSelectEvent }) => {
  return (
    <div className="flex-1 overflow-y-auto px-4 sm:px-8 py-6">
      <div className="max-w-6xl mx-auto space-y-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <span className="micro-label text-accent">
              Tenant Compliance Ledger
            </span>
            <h2 className="mt-1 font-display text-2xl font-bold text-primary flex items-center gap-2.5">
              <ScrollText className="w-5 h-5 text-accent" />
              Immutable Audit Log
            </h2>
            <p className="text-xs text-secondary mt-1">
              Tenant-isolated event ledger recording every automated routing
              decision and operator intervention.
            </p>
          </div>
          <span className="rounded-full border border-border-default bg-elevated/70 px-3 py-1 font-mono text-[11px] text-secondary">
            {logs.length} entries
          </span>
        </div>

        <div className="overflow-x-auto rounded-2xl border border-border-default bg-elevated/70 backdrop-blur-md">
          <table className="w-full text-left text-xs">
            <thead className="bg-base/75 text-secondary border-b border-border-default font-mono uppercase tracking-[0.14em] text-[10px]">
              <tr>
                <th className="py-3 px-4">Timestamp</th>
                <th className="py-3 px-3">Actor</th>
                <th className="py-3 px-3">Action</th>
                <th className="py-3 px-3">Event</th>
                <th className="py-3 px-4">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-default/60">
              {logs.map((entry) => {
                const isOperator = entry.actor === "OPERATOR";
                const badgeStyle =
                  ACTION_COLORS[entry.action] ||
                  "bg-base text-secondary border-border-default";

                return (
                  <tr
                    key={entry.id}
                    className="hover:bg-white/[0.025] transition-colors"
                  >
                    <td className="py-3 px-4 font-mono text-[11px] text-secondary whitespace-nowrap">
                      {entry.created_at
                        ? new Date(entry.created_at).toLocaleString()
                        : ""}
                    </td>
                    <td className="py-3 px-3">
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-mono uppercase tracking-wider ${
                          isOperator
                            ? "bg-[#e8b86d]/14 text-gold border border-[#e8b86d]/35"
                            : "bg-base text-secondary border border-border-default"
                        }`}
                      >
                        {isOperator ? (
                          <User className="w-3 h-3" />
                        ) : (
                          <Bot className="w-3 h-3" />
                        )}
                        {entry.actor}
                      </span>
                    </td>
                    <td className="py-3 px-3">
                      <span
                        className={`inline-block rounded-full border px-2.5 py-0.5 text-[10px] font-mono font-semibold uppercase tracking-wider ${badgeStyle}`}
                      >
                        {entry.action}
                      </span>
                    </td>
                    <td className="py-3 px-3 font-mono text-[11px]">
                      <button
                        type="button"
                        onClick={() => onSelectEvent?.(entry.event_id)}
                        className="text-accent hover:text-accent-hover hover:underline transition-colors"
                      >
                        {entry.event_id.slice(0, 8)}
                      </button>
                    </td>
                    <td className="py-3 px-4 font-mono text-[11px] text-secondary max-w-md truncate">
                      {JSON.stringify(entry.details)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
