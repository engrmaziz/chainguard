import React from "react";
import { Bot, User, ScrollText } from "lucide-react";
import type { AuditLogEntry } from "../types";

interface Props {
  logs: AuditLogEntry[];
  onSelectEvent?: (eventId: string) => void;
}

const ACTION_COLORS: Record<string, string> = {
  INGESTED: "bg-zinc-800 text-zinc-300 border-zinc-700",
  AUTO_LOGGED: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  ROUTED_HITL: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  APPROVED: "bg-emerald-600/20 text-emerald-300 border-emerald-500/40",
  EDITED_MAPPING: "bg-indigo-500/15 text-indigo-300 border-indigo-500/30",
  DISMISSED: "bg-rose-500/15 text-rose-300 border-rose-500/30",
};

export const AuditLogDrawer: React.FC<Props> = ({ logs, onSelectEvent }) => {
  return (
    <div className="flex-1 overflow-y-auto p-6 space-y-4 bg-zinc-950">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-zinc-100 flex items-center gap-2">
            <ScrollText className="w-5 h-5 text-indigo-400" />
            Immutable Tenant Audit Log
          </h2>
          <p className="text-xs text-zinc-400 mt-0.5">
            PostgreSQL RLS-isolated event ledger recording every automated
            routing decision and operator intervention.
          </p>
        </div>
        <span className="text-xs font-mono text-zinc-500">
          {logs.length} entries
        </span>
      </div>

      <div className="overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-900/50">
        <table className="w-full text-left text-xs">
          <thead className="bg-zinc-900 text-zinc-400 border-b border-zinc-800 uppercase text-[10px]">
            <tr>
              <th className="py-2.5 px-3">Timestamp</th>
              <th className="py-2.5 px-3">Actor</th>
              <th className="py-2.5 px-3">Action</th>
              <th className="py-2.5 px-3">Event</th>
              <th className="py-2.5 px-3">Details</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-800/70">
            {logs.map((entry) => {
              const isOperator = entry.actor === "OPERATOR";
              const badgeStyle =
                ACTION_COLORS[entry.action] ||
                "bg-zinc-800 text-zinc-300 border-zinc-700";

              return (
                <tr key={entry.id} className="hover:bg-zinc-900/70">
                  <td className="py-2.5 px-3 font-mono text-[11px] text-zinc-400 whitespace-nowrap">
                    {entry.created_at
                      ? new Date(entry.created_at).toLocaleString()
                      : ""}
                  </td>
                  <td className="py-2.5 px-3">
                    <span
                      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] font-mono ${
                        isOperator
                          ? "bg-indigo-500/20 text-indigo-300"
                          : "bg-zinc-800 text-zinc-300"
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
                  <td className="py-2.5 px-3">
                    <span
                      className={`inline-block rounded border px-2 py-0.5 text-[10px] font-mono font-semibold ${badgeStyle}`}
                    >
                      {entry.action}
                    </span>
                  </td>
                  <td className="py-2.5 px-3 font-mono text-[11px]">
                    <button
                      type="button"
                      onClick={() => onSelectEvent?.(entry.event_id)}
                      className="text-indigo-400 hover:underline"
                    >
                      {entry.event_id.slice(0, 8)}
                    </button>
                  </td>
                  <td className="py-2.5 px-3 font-mono text-[11px] text-zinc-400 max-w-md truncate">
                    {JSON.stringify(entry.details)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};
