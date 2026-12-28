import React, { useState } from "react";
import { CheckCircle, Edit3, XCircle, Loader2 } from "lucide-react";
import type { DisruptionEvent, Supplier } from "../types";

interface Props {
  incident: DisruptionEvent;
  suppliers: Supplier[];
  busy: boolean;
  onApprove: () => void;
  onEditMapping: (supplierId: string) => void;
  onDismiss: () => void;
}

export const ActionBar: React.FC<Props> = ({
  incident,
  suppliers,
  busy,
  onApprove,
  onEditMapping,
  onDismiss,
}) => {
  const [selectedSupplierId, setSelectedSupplierId] = useState<string>(
    incident.resolved_supplier_id || ""
  );
  const [showOverride, setShowOverride] = useState(false);

  const isFinalized =
    incident.status === "APPROVED" || incident.status === "DISMISSED";

  return (
    <div className="sticky bottom-0 z-20 border-t border-zinc-800 bg-zinc-950/95 backdrop-blur px-6 py-3.5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={busy || isFinalized}
            onClick={onApprove}
            className="inline-flex items-center gap-2 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 disabled:cursor-not-allowed px-4 py-2 text-xs font-semibold text-white shadow-sm transition-colors"
          >
            {busy ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <CheckCircle className="w-3.5 h-3.5" />
            )}
            Approve &amp; Dispatch
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() => setShowOverride((v) => !v)}
            className="inline-flex items-center gap-2 rounded-md border border-zinc-700 bg-zinc-900 hover:bg-zinc-800 px-3.5 py-2 text-xs font-medium text-zinc-200 transition-colors"
          >
            <Edit3 className="w-3.5 h-3.5 text-indigo-400" />
            Edit Entity Mapping
          </button>

          <button
            type="button"
            disabled={busy || incident.status === "DISMISSED"}
            onClick={onDismiss}
            className="inline-flex items-center gap-2 rounded-md border border-zinc-800 bg-zinc-900 hover:bg-rose-950/50 hover:border-rose-800/60 hover:text-rose-300 disabled:opacity-40 px-3.5 py-2 text-xs font-medium text-zinc-400 transition-colors"
          >
            <XCircle className="w-3.5 h-3.5" />
            Dismiss False Alarm
          </button>
        </div>

        <div className="text-[11px] font-mono text-zinc-500">
          Status:{" "}
          <span
            className={`font-semibold ${
              incident.status === "APPROVED"
                ? "text-emerald-400"
                : incident.status === "DISMISSED"
                  ? "text-zinc-400"
                  : incident.status === "EDITED"
                    ? "text-indigo-400"
                    : "text-amber-400"
            }`}
          >
            {incident.status}
          </span>
        </div>
      </div>

      {showOverride && (
        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-md border border-indigo-500/30 bg-indigo-950/20 p-2.5">
          <span className="text-xs text-indigo-200 font-medium">
            Override ERP Supplier:
          </span>
          <select
            value={selectedSupplierId}
            onChange={(e) => setSelectedSupplierId(e.target.value)}
            className="flex-1 min-w-[240px] rounded border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-100 focus:outline-none focus:border-indigo-500"
          >
            <option value="">-- Select ERP Supplier --</option>
            {suppliers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} ({s.erp_code}) — {s.country}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={busy || !selectedSupplierId}
            onClick={() => {
              if (selectedSupplierId) {
                onEditMapping(selectedSupplierId);
                setShowOverride(false);
              }
            }}
            className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 px-3 py-1.5 text-xs font-semibold text-white"
          >
            Recalculate Blast Radius
          </button>
        </div>
      )}
    </div>
  );
};
