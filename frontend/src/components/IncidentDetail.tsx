import React, { useEffect, useState } from "react";
import {
  Activity,
  DollarSign,
  FileText,
  Gauge,
  Mail,
  Package,
  Sparkles,
  Timer,
} from "lucide-react";
import type { DisruptionEvent, Supplier } from "../types";
import { ActionBar } from "./ActionBar";
import { BackupComparison } from "./BackupComparison";
import { HighlightedText } from "./HighlightedText";

interface Props {
  incident: DisruptionEvent | null;
  suppliers: Supplier[];
  busy: boolean;
  onApprove: (eventId: string, draftedEmail: string, optionId?: string) => void;
  onEditMapping: (eventId: string, supplierId: string) => void;
  onDismiss: (eventId: string) => void;
}

const fmtUsd = (val: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(val);

export const IncidentDetail: React.FC<Props> = ({
  incident,
  suppliers,
  busy,
  onApprove,
  onEditMapping,
  onDismiss,
}) => {
  const [emailDraft, setEmailDraft] = useState<string>("");
  const [selectedOptionId, setSelectedOptionId] = useState<string | undefined>(
    undefined
  );

  useEffect(() => {
    if (incident) {
      setEmailDraft(incident.drafted_email || "");
      setSelectedOptionId(
        incident.recommended_action?.mitigation?.recommended_option_id ||
          incident.recommended_action?.blast_radius?.backup_options?.[0]
            ?.option_id
      );
    }
  }, [incident?.id, incident?.drafted_email, incident?.resolved_supplier_id]);

  if (!incident) {
    return (
      <div className="flex-1 flex items-center justify-center text-sm text-zinc-500 bg-zinc-950">
        Select an incident from the triage queue to inspect blast radius and
        mitigation options.
      </div>
    );
  }

  const br = incident.recommended_action?.blast_radius;
  const mitigation = incident.recommended_action?.mitigation;
  const affectedCount = br?.affected_pos_count ?? br?.affected_pos?.length ?? 0;
  const confPct = Math.round(incident.resolution_confidence * 100);
  const dts = incident.days_to_stockout;
  const dtsPct =
    dts !== null ? Math.min(100, Math.max(5, Math.round((dts / 21) * 100))) : 0;

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden bg-zinc-950">
      <div className="flex-1 overflow-y-auto px-6 py-5 space-y-6">
        {/* Top Metadata Header */}
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-zinc-800 pb-4">
          <div>
            <div className="flex items-center gap-2 text-xs font-mono text-zinc-400">
              <span className="rounded bg-zinc-900 border border-zinc-800 px-2 py-0.5 text-zinc-300">
                {incident.source_type}
              </span>
              <span className="rounded bg-zinc-900 border border-zinc-800 px-2 py-0.5 uppercase">
                LANG: {incident.language}
              </span>
              <span className="inline-flex items-center gap-1 text-zinc-400">
                <Timer className="w-3.5 h-3.5 text-indigo-400" />
                {incident.processing_latency_ms}ms CPU
              </span>
              {incident.llm_invoked ? (
                <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 border border-amber-500/30 px-2 py-0.5 text-amber-300">
                  <Sparkles className="w-3 h-3" />
                  HITL + Synthesis
                </span>
              ) : (
                <span className="rounded bg-emerald-500/15 border border-emerald-500/30 px-2 py-0.5 text-emerald-300">
                  Zero-LLM Local NLP
                </span>
              )}
            </div>
            <h2 className="mt-2 text-lg font-semibold text-zinc-100">
              {incident.resolved_supplier_name || "Unresolved Supplier Alert"}
              {incident.resolved_supplier_erp_code && (
                <span className="ml-2 text-xs font-mono font-normal text-zinc-400">
                  [{incident.resolved_supplier_erp_code}]
                </span>
              )}
            </h2>
          </div>

          <div className="text-right text-[11px] font-mono text-zinc-500">
            <div>EVENT ID: {incident.id.slice(0, 8)}</div>
            <div>
              {incident.created_at
                ? new Date(incident.created_at).toLocaleString()
                : ""}
            </div>
          </div>
        </div>

        {/* Blast-Radius KPI Grid */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {/* Days to Stockout Gauge */}
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5">
            <div className="flex items-center justify-between text-[11px] text-zinc-400">
              <span className="uppercase tracking-wider">Days to Stockout</span>
              <Gauge className="w-3.5 h-3.5 text-amber-400" />
            </div>
            <div className="mt-1.5 text-xl font-mono font-bold text-zinc-100">
              {dts !== null ? `${dts.toFixed(1)}d` : "N/A"}
            </div>
            <div className="mt-2 h-1.5 w-full rounded-full bg-zinc-800 overflow-hidden">
              <div
                className={`h-full rounded-full ${
                  dts !== null && dts < 6
                    ? "bg-rose-500"
                    : dts !== null && dts < 12
                      ? "bg-amber-500"
                      : "bg-emerald-500"
                }`}
                style={{ width: `${dtsPct}%` }}
              />
            </div>
          </div>

          {/* Affected POs */}
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5">
            <div className="flex items-center justify-between text-[11px] text-zinc-400">
              <span className="uppercase tracking-wider">Affected POs</span>
              <Package className="w-3.5 h-3.5 text-cyan-400" />
            </div>
            <div className="mt-1.5 text-xl font-mono font-bold text-zinc-100">
              {affectedCount}
            </div>
            <div className="mt-1 text-[11px] text-zinc-500">
              Active in-transit / delayed
            </div>
          </div>

          {/* Revenue at Risk */}
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5">
            <div className="flex items-center justify-between text-[11px] text-zinc-400">
              <span className="uppercase tracking-wider">Revenue at Risk</span>
              <DollarSign className="w-3.5 h-3.5 text-rose-400" />
            </div>
            <div
              className={`mt-1.5 text-xl font-mono font-bold ${
                incident.revenue_at_risk_usd >= 10000
                  ? "text-rose-400"
                  : "text-zinc-100"
              }`}
            >
              {fmtUsd(incident.revenue_at_risk_usd)}
            </div>
            <div className="mt-1 text-[11px] text-zinc-500">
              HITL threshold: $10,000
            </div>
          </div>

          {/* Resolution Confidence */}
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-3.5">
            <div className="flex items-center justify-between text-[11px] text-zinc-400">
              <span className="uppercase tracking-wider">RRF Confidence</span>
              <Activity className="w-3.5 h-3.5 text-indigo-400" />
            </div>
            <div className="mt-1.5 text-xl font-mono font-bold text-zinc-100">
              {confPct}%
            </div>
            <div className="mt-1 text-[11px] text-zinc-500">
              Auto threshold: 85%
            </div>
          </div>
        </div>

        {/* Source Evidence */}
        <section className="space-y-2">
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-zinc-300">
            <FileText className="w-3.5 h-3.5 text-indigo-400" />
            Source Evidence &amp; Entity Spans
          </div>
          <HighlightedText
            text={incident.raw_text}
            entities={incident.extracted_entities || []}
          />
        </section>

        {/* Executive Mitigation Synthesis */}
        {mitigation && (
          <section className="rounded-lg border border-indigo-500/30 bg-indigo-950/15 p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-indigo-300">
                <Sparkles className="w-3.5 h-3.5" />
                Mitigation Synthesis
              </span>
              <span className="text-[10px] font-mono text-indigo-400/80 uppercase">
                {mitigation.llm_mode}
              </span>
            </div>
            <p className="text-xs text-zinc-200 leading-relaxed">
              {mitigation.executive_summary}
            </p>
            <p className="text-[11px] text-zinc-400 leading-relaxed border-t border-indigo-500/20 pt-2">
              <strong className="text-zinc-300">Trade-Off Rationale:</strong>{" "}
              {mitigation.rationale}
            </p>
          </section>
        )}

        {/* Backup Supplier Comparison */}
        <section className="space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
            Backup Supplier Mitigation Comparison (Ranked by Net Savings)
          </div>
          <BackupComparison
            blastRadius={br}
            selectedOptionId={selectedOptionId}
            onSelectOption={setSelectedOptionId}
          />
        </section>

        {/* Affected POs Compact Table */}
        {br && br.affected_pos.length > 0 && (
          <section className="space-y-2">
            <div className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
              Affected Active Purchase Orders ({br.affected_pos.length})
            </div>
            <div className="overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-900/40">
              <table className="w-full text-left text-xs">
                <thead className="bg-zinc-900 text-zinc-400 border-b border-zinc-800 uppercase text-[10px]">
                  <tr>
                    <th className="py-2 px-3">PO #</th>
                    <th className="py-2 px-3">SKU</th>
                    <th className="py-2 px-3 text-right">Qty</th>
                    <th className="py-2 px-3">Orig -&gt; Delayed ETA</th>
                    <th className="py-2 px-3 text-right">Stockout Gap</th>
                    <th className="py-2 px-3 text-right">Rev at Risk</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/60 font-mono text-[11px]">
                  {br.affected_pos.map((po) => (
                    <tr key={po.po_id} className="hover:bg-zinc-900/70">
                      <td className="py-2 px-3 text-cyan-300">{po.po_number}</td>
                      <td className="py-2 px-3 font-sans text-zinc-200">
                        <span className="font-mono text-teal-300 mr-1.5">
                          {po.sku_code}
                        </span>
                        {po.sku_name}
                      </td>
                      <td className="py-2 px-3 text-right text-zinc-300">
                        {po.quantity.toLocaleString()}
                      </td>
                      <td className="py-2 px-3 text-zinc-400">
                        {po.expected_eta} -&gt;{" "}
                        <span className="text-rose-300">{po.delayed_eta}</span>
                      </td>
                      <td className="py-2 px-3 text-right text-amber-300">
                        {po.stockout_gap_days.toFixed(1)}d
                      </td>
                      <td className="py-2 px-3 text-right text-rose-400 font-semibold">
                        {fmtUsd(po.revenue_at_risk_usd)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {/* Editable Drafted Expedite Email */}
        <section className="space-y-2 pb-4">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-300">
              <Mail className="w-3.5 h-3.5 text-emerald-400" />
              Drafted Expedite Email (Editable)
            </span>
            <span className="text-[11px] text-zinc-500">
              Dispatched on Approve &amp; Dispatch
            </span>
          </div>
          <textarea
            rows={10}
            value={emailDraft}
            onChange={(e) => setEmailDraft(e.target.value)}
            placeholder="No expedite email drafted for auto-logged / false-alarm events. You may type a manual supplier dispatch notice here."
            className="w-full rounded-lg border border-zinc-800 bg-zinc-900/80 p-3.5 font-mono text-xs leading-relaxed text-zinc-200 focus:outline-none focus:border-indigo-500"
          />
        </section>
      </div>

      {/* Sticky Bottom Action Bar */}
      <ActionBar
        incident={incident}
        suppliers={suppliers}
        busy={busy}
        onApprove={() =>
          onApprove(incident.id, emailDraft, selectedOptionId)
        }
        onEditMapping={(supId) => onEditMapping(incident.id, supId)}
        onDismiss={() => onDismiss(incident.id)}
      />
    </div>
  );
};
