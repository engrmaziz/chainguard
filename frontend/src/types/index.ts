export type Severity = "LOW" | "MEDIUM" | "CRITICAL";
export type RoutingDecision = "AUTO_LOGGED" | "HITL_REVIEW" | "FALSE_ALARM";
export type EventStatus = "OPEN" | "APPROVED" | "EDITED" | "DISMISSED";
export type SourceType = "EMAIL" | "CARRIER_NOTE" | "NEWS" | "PDF_OCR";

export interface Tenant {
  id: string;
  name: string;
  slug: string;
}

export interface Supplier {
  id: string;
  erp_code: string;
  name: string;
  aliases: string[];
  country: string;
  primary_port: string;
  lead_time_days: number;
  reliability_score: number;
}

export interface ExtractedEntity {
  text: string;
  label:
    | "supplier_name"
    | "location_port"
    | "po_number"
    | "sku_code"
    | "delay_days"
    | "disruption_type"
    | string;
  start: number;
  end: number;
  score: number;
}

export interface AffectedPO {
  po_id: string;
  po_number: string;
  sku_code: string;
  sku_name: string;
  quantity: number;
  expected_eta: string;
  delayed_eta: string;
  current_stock: number;
  daily_burn_rate: number;
  unit_margin_usd: number;
  days_to_stockout: number;
  stockout_gap_days: number;
  revenue_at_risk_usd: number;
}

export interface BackupOption {
  option_id: string;
  backup_supplier_id: string;
  backup_supplier_name: string;
  backup_erp_code: string;
  country: string;
  mode: "AIR_FREIGHT" | "SEA_FREIGHT" | string;
  lead_time_days: number;
  freight_cost_usd: number;
  unit_cost_delta_usd: number;
  unit_cost_delta_pct: number;
  total_mitigation_cost_usd: number;
  residual_risk_usd: number;
  net_savings_usd: number;
}

export interface BlastRadiusData {
  supplier_id: string | null;
  supplier_name: string | null;
  supplier_erp_code: string | null;
  delay_days: number;
  days_to_stockout: number | null;
  revenue_at_risk_usd: number;
  affected_pos_count: number;
  affected_pos: AffectedPO[];
  backup_options: BackupOption[];
}

export interface MitigationSummary {
  executive_summary: string;
  recommended_option_id: string;
  rationale: string;
  expedite_email_subject: string;
  llm_mode: string;
}

export interface DisruptionEvent {
  id: string;
  tenant_id: string;
  source_type: SourceType;
  raw_text: string;
  language: string;
  extracted_entities: ExtractedEntity[];
  resolved_supplier_id: string | null;
  resolved_supplier_name: string | null;
  resolved_supplier_erp_code: string | null;
  resolution_confidence: number;
  severity: Severity;
  days_to_stockout: number | null;
  revenue_at_risk_usd: number;
  routing_decision: RoutingDecision;
  recommended_action: {
    triage_reasons?: string[];
    delay_days?: number;
    urgency_score?: number;
    blast_radius?: BlastRadiusData;
    mitigation?: MitigationSummary;
  };
  drafted_email: string | null;
  status: EventStatus;
  processing_latency_ms: number;
  llm_invoked: boolean;
  created_at: string;
}

export interface AuditLogEntry {
  id: string;
  event_id: string;
  actor: "SYSTEM" | "OPERATOR" | string;
  action: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface MetricsResponse {
  total_processed: number;
  routing_breakdown: {
    HITL_REVIEW: number;
    AUTO_LOGGED: number;
    FALSE_ALARM: number;
  };
  status_breakdown: {
    APPROVED: number;
    DISMISSED: number;
    OPEN: number;
  };
  p50_latency_ms: number;
  p95_latency_ms: number;
  avg_latency_ms: number;
  nlp_offload_rate_pct: number;
  llm_invoked_count: number;
  total_revenue_at_risk_usd: number;
  total_revenue_protected_usd: number;
  unit_economics: {
    chainguard_cost_per_10k_usd: number;
    naive_llm_cost_per_10k_usd: number;
    cost_reduction_pct: number;
    chainguard_p50_latency_ms: number;
    naive_llm_p50_latency_ms: number;
  };
  latest_benchmark_md: string | null;
}
