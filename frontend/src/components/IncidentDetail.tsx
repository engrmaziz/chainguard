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
      <div className="flex-1 flex items-center justify-center p-8 text-sm text-secondary">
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
    <div className="flex-1 flex flex-col min-w-0 min-h-0 h-full overflow-hidden">
      <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-7 py-6 space-y-6">
        {/* Top Metadata Header */}
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-border-default pb-5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 font-mono text-[10.5px] uppercase tracking-[0.12em]">
              <span className="rounded-full bg-elevated border border-border-default px-2.5 py-0.5 text-primary">
                {incident.source_type}
              </span>
              <span className="rounded-full bg-elevated border border-border-default px-2.5 py-0.5 text-secondary">
                LANG: {incident.language}
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-elevated border border-border-default px-2.5 py-0.5 text-accent">
                <Timer className="w-3 h-3" />
                {incident.processing_latency_ms}ms
              </span>
              {incident.llm_invoked ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-[#e8b86d]/14 border border-[#e8b86d]/40 px-2.5 py-0.5 text-gold">
                  <Sparkles className="w-3 h-3" />
                  HITL + Synthesis
                </span>
              ) : (
                <span className="rounded-full bg-[#2ee6d6]/12 border border-[#2ee6d6]/35 px-2.5 py-0.5 text-accent">
                  Zero-LLM Local NLP
                </span>
              )}
            </div>
            <h2 className="mt-3 font-display text-xl sm:text-2xl font-bold text-primary tracking-tight">
              {incident.resolved_supplier_name || "Unresolved Supplier Alert"}
              {incident.resolved_supplier_erp_code && (
                <span className="ml-2.5 text-xs font-mono font-normal text-accent/90">
                  [{incident.resolved_supplier_erp_code}]
                </span>
              )}
            </h2>
          </div>

          <div className="text-left sm:text-right font-mono text-[11px] text-secondary shrink-0">
            <div>EVENT // {incident.id.slice(0, 8)}</div>
            <div className="mt-0.5">
              {incident.created_at
                ? new Date(incident.created_at).toLocaleString()
                : ""}
            </div>
          </div>
        </div>

        {/* Blast-Radius KPI Grid */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
          {/* Days to Stockout Gauge */}
          <div className="rounded-xl border border-border-default bg-elevated/70 backdrop-blur-md p-4 hover:border-border-elevated transition-colors">
            <div className="flex items-center justify-between">
              <span className="micro-label text-secondary">Days to Stockout</span>
              <Gauge className="w-4 h-4 text-gold" />
            </div>
            <div className="mt-2 text-2xl font-mono font-bold text-primary">
              {dts !== null ? `${dts.toFixed(1)}d` : "N/A"}
            </div>
            <div className="mt-2.5 h-1.5 w-full rounded-full bg-base overflow-hidden border border-border-default/60">
              <div
                className={`h-full rounded-full ${
                  dts !== null && dts < 6
                    ? "bg-rose-400"
                    : dts !== null && dts < 12
                      ? "bg-gold"
                      : "bg-accent"
                }`}
                style={{ width: `${dtsPct}%` }}
              />
            </div>
          </div>

          {/* Affected POs */}
          <div className="rounded-xl border border-border-default bg-elevated/70 backdrop-blur-md p-4 hover:border-border-elevated transition-colors">
            <div className="flex items-center justify-between">
              <span className="micro-label text-secondary">Affected POs</span>
              <Package className="w-4 h-4 text-accent" />
            </div>
            <div className="mt-2 text-2xl font-mono font-bold text-primary">
              {affectedCount}
            </div>
            <div className="mt-1.5 text-[11px] text-secondary">
              Active in-transit / delayed
            </div>
          </div>

          {/* Revenue at Risk */}
          <div className="rounded-xl border border-border-default bg-elevated/70 backdrop-blur-md p-4 hover:border-border-elevated transition-colors">
            <div className="flex items-center justify-between">
              <span className="micro-label text-secondary">Revenue at Risk</span>
              <DollarSign className="w-4 h-4 text-rose-400" />
            </div>
            <div
              className={`mt-2 text-2xl font-mono font-bold ${
                incident.revenue_at_risk_usd >= 10000
                  ? "text-rose-300"
                  : "text-primary"
              }`}
            >
              {fmtUsd(incident.revenue_at_risk_usd)}
            </div>
            <div className="mt-1.5 text-[11px] text-secondary font-mono">
              HITL threshold: $10,000
            </div>
          </div>

          {/* Resolution Confidence */}
          <div className="rounded-xl border border-border-default bg-elevated/70 backdrop-blur-md p-4 hover:border-border-elevated transition-colors">
            <div className="flex items-center justify-between">
              <span className="micro-label text-secondary">RRF Confidence</span>
              <Activity className="w-4 h-4 text-accent" />
            </div>
            <div className="mt-2 text-2xl font-mono font-bold text-accent">
              {confPct}%
            </div>
            <div className="mt-1.5 text-[11px] text-secondary font-mono">
              Auto threshold: 85%
            </div>
          </div>
        </div>

        {/* Source Evidence */}
        <section className="space-y-2.5">
          <div className="flex items-center gap-2 micro-label text-accent">
            <FileText className="w-3.5 h-3.5" />
            Source Evidence &amp; Entity Spans
          </div>
          <HighlightedText
            text={incident.raw_text}
            entities={incident.extracted_entities || []}
          />
        </section>

        {/* Executive Mitigation Synthesis (Signature maziz.me HUD Corners Card) */}
        {mitigation && (
          <section className="relative overflow-hidden rounded-2xl border border-accent/30 bg-elevated/75 backdrop-blur-xl p-5 hud-corners space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 micro-label text-accent">
                <Sparkles className="w-3.5 h-3.5 text-gold" />
                Mitigation Synthesis
              </span>
              <span className="rounded-full border border-border-default bg-base/70 px-2.5 py-0.5 font-mono text-[10px] text-secondary uppercase tracking-wider">
                {mitigation.llm_mode}
              </span>
            </div>
            <p className="text-sm text-primary leading-relaxed">
              {mitigation.executive_summary}
            </p>
            <p className="text-xs text-secondary leading-relaxed border-t border-border-default pt-2.5">
              <strong className="text-gold font-medium">
                Trade-Off Rationale:
              </strong>{" "}
              {mitigation.rationale}
            </p>
          </section>
        )}

        {/* Backup Supplier Comparison */}
        <section className="space-y-2.5">
          <div className="micro-label text-secondary">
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
          <section className="space-y-2.5">
            <div className="micro-label text-secondary">
              Affected Active Purchase Orders ({br.affected_pos.length})
            </div>
            <div className="overflow-x-auto rounded-xl border border-border-default bg-elevated/60 backdrop-blur-md">
              <table className="w-full text-left text-xs">
                <thead className="bg-base/70 text-secondary border-b border-border-default font-mono uppercase tracking-[0.14em] text-[10px]">
                  <tr>
                    <th className="py-2.5 px-4">PO #</th>
                    <th className="py-2.5 px-3">SKU</th>
                    <th className="py-2.5 px-3 text-right">Qty</th>
                    <th className="py-2.5 px-3">Orig -&gt; Delayed ETA</th>
                    <th className="py-2.5 px-3 text-right">Stockout Gap</th>
                    <th className="py-2.5 px-4 text-right">Rev at Risk</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-default/60 font-mono text-[11px]">
                  {br.affected_pos.map((po) => (
                    <tr
                      key={po.po_id}
                      className="hover:bg-white/[0.025] transition-colors"
                    >
                      <td className="py-2.5 px-4 text-accent font-medium">
                        {po.po_number}
                      </td>
                      <td className="py-2.5 px-3 font-sans text-primary">
                        <span className="font-mono text-gold mr-1.5">
                          {po.sku_code}
                        </span>
                        {po.sku_name}
                      </td>
                      <td className="py-2.5 px-3 text-right text-primary">
                        {po.quantity.toLocaleString()}
                      </td>
                      <td className="py-2.5 px-3 text-secondary">
                        {po.expected_eta} -&gt;{" "}
                        <span className="text-rose-300">{po.delayed_eta}</span>
                      </td>
                      <td className="py-2.5 px-3 text-right text-gold">
                        {po.stockout_gap_days.toFixed(1)}d
                      </td>
                      <td className="py-2.5 px-4 text-right text-rose-300 font-semibold">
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
        <section className="space-y-2.5 pb-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 micro-label text-accent">
              <Mail className="w-3.5 h-3.5" />
              Drafted Expedite Email (Editable)
            </span>
            <span className="font-mono text-[10.5px] text-secondary">
              Dispatched on Approve &amp; Dispatch
            </span>
          </div>
          <textarea
            rows={10}
            value={emailDraft}
            onChange={(e) => setEmailDraft(e.target.value)}
            placeholder="No expedite email drafted for auto-logged / false-alarm events. You may compose a manual supplier dispatch notice here."
            className="w-full rounded-xl border border-border-default bg-base/85 p-4 font-mono text-xs leading-relaxed text-primary placeholder:text-secondary/60 focus:outline-none focus:border-accent transition-colors"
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
