import type {
  AuditLogEntry,
  DisruptionEvent,
  MetricsResponse,
  Supplier,
  Tenant,
} from "../types";

const API_BASE = "/api";

async function apiFetch<T>(
  path: string,
  tenantId: string | null,
  init?: RequestInit
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init?.headers as Record<string, string>),
  };
  if (tenantId) {
    headers["X-Tenant-ID"] = tenantId;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(`API ${res.status}: ${body || res.statusText}`);
  }
  return (await res.json()) as T;
}

export const apiClient = {
  getTenants: () => apiFetch<Tenant[]>("/tenants", null),

  getSuppliers: (tenantId: string) =>
    apiFetch<Supplier[]>("/suppliers", tenantId),

  getIncidents: (tenantId: string) =>
    apiFetch<DisruptionEvent[]>("/incidents", tenantId),

  simulateRandom: (tenantId: string) =>
    apiFetch<DisruptionEvent>("/simulate/random", tenantId, {
      method: "POST",
    }),

  approveIncident: (
    tenantId: string,
    eventId: string,
    draftedEmail: string,
    selectedOptionId?: string
  ) =>
    apiFetch<DisruptionEvent>(`/incidents/${eventId}/approve`, tenantId, {
      method: "POST",
      body: JSON.stringify({
        drafted_email: draftedEmail,
        selected_option_id: selectedOptionId,
      }),
    }),

  editMapping: (tenantId: string, eventId: string, supplierId: string) =>
    apiFetch<DisruptionEvent>(`/incidents/${eventId}/edit-mapping`, tenantId, {
      method: "POST",
      body: JSON.stringify({ supplier_id: supplierId }),
    }),

  dismissIncident: (tenantId: string, eventId: string, reason?: string) =>
    apiFetch<DisruptionEvent>(`/incidents/${eventId}/dismiss`, tenantId, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),

  getMetrics: (tenantId: string) =>
    apiFetch<MetricsResponse>("/metrics", tenantId),

  getAuditLogs: (tenantId: string) =>
    apiFetch<AuditLogEntry[]>("/audit-logs", tenantId),

  createEventStream: (tenantId: string) =>
    new EventSource(
      `${API_BASE}/incidents/stream?tenant_id=${encodeURIComponent(tenantId)}`
    ),
};
