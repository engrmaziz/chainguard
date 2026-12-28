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
    <div className="sticky bottom-0 z-20 border-t border-border-default bg-base/85 backdrop-blur-xl px-4 sm:px-6 py-3.5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={busy || isFinalized}
            onClick={onApprove}
            className="inline-flex items-center gap-2 rounded-full bg-gold hover:bg-gold-hover disabled:opacity-40 disabled:cursor-not-allowed px-5 py-2 text-xs font-semibold text-base shadow-gold-glow transition-all"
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
            className="inline-flex items-center gap-2 rounded-full border border-accent/45 bg-transparent hover:bg-accent/10 px-4 py-2 text-xs font-semibold text-accent transition-colors"
          >
            <Edit3 className="w-3.5 h-3.5" />
            Edit Entity Mapping
          </button>

          <button
            type="button"
            disabled={busy || incident.status === "DISMISSED"}
            onClick={onDismiss}
            className="inline-flex items-center gap-2 rounded-full border border-border-default bg-elevated/80 hover:border-rose-400/50 hover:text-rose-300 disabled:opacity-40 px-4 py-2 text-xs font-medium text-secondary transition-colors"
          >
            <XCircle className="w-3.5 h-3.5" />
            Dismiss False Alarm
          </button>
        </div>

        <div className="micro-label text-secondary">
          Status:{" "}
          <span
            className={`font-semibold ${
              incident.status === "APPROVED"
                ? "text-accent"
                : incident.status === "DISMISSED"
                  ? "text-secondary"
                  : incident.status === "EDITED"
                    ? "text-gold"
                    : "text-primary"
            }`}
          >
            {incident.status}
          </span>
        </div>
      </div>

      {showOverride && (
        <div className="mt-3 flex flex-wrap items-center gap-2.5 rounded-xl border border-border-elevated bg-elevated/90 p-3">
          <span className="micro-label text-accent">Override ERP Supplier:</span>
          <select
            value={selectedSupplierId}
            onChange={(e) => setSelectedSupplierId(e.target.value)}
            className="flex-1 min-w-[220px] rounded-full border border-border-default bg-base px-3.5 py-1.5 text-xs text-primary focus:outline-none focus:border-accent"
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
            className="rounded-full bg-accent hover:bg-accent-hover disabled:opacity-40 px-4 py-1.5 text-xs font-semibold text-base transition-colors"
          >
            Recalculate Blast Radius
          </button>
        </div>
      )}
    </div>
  );
};
