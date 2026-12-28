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
  bootstrapIfEmpty: () =>
    apiFetch<{ status: string }>("/admin/bootstrap", null, {
      method: "POST",
    }),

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

  /**
   * Subscribe to SSE stream with automatic fallback to 10-second polling
   * when serverless functions (e.g. Vercel) close long-lived connections.
   */
  subscribeLiveUpdates: (
    tenantId: string,
    callbacks: {
      onCreated: (ev: DisruptionEvent) => void;
      onUpdated: (ev: DisruptionEvent) => void;
      onPollRefresh: () => void;
    }
  ): (() => void) => {
    let pollTimer: number | null = null;
    let closed = false;

    const startPollingFallback = () => {
      if (closed || pollTimer !== null) return;
      pollTimer = window.setInterval(() => {
        if (!closed) {
          callbacks.onPollRefresh();
        }
      }, 10000);
    };

    let es: EventSource | null = null;
    const closeAndPoll = () => {
      if (es) {
        es.close();
        es = null;
      }
      startPollingFallback();
    };

    try {
      es = new EventSource(
        `${API_BASE}/incidents/stream?tenant_id=${encodeURIComponent(tenantId)}`
      );

      es.addEventListener("connected", (e: MessageEvent) => {
        try {
          const info = JSON.parse(e.data) as { mode?: string };
          if (info.mode === "polling") {
            // Vercel serverless closed cleanly -> switch to 10s polling without SSE reconnect loop
            closeAndPoll();
          }
        } catch {
          // ignore
        }
      });

      es.addEventListener("incident_created", (e: MessageEvent) => {
        try {
          callbacks.onCreated(JSON.parse(e.data) as DisruptionEvent);
        } catch {
          // ignore malformed SSE frame
        }
      });

      es.addEventListener("incident_updated", (e: MessageEvent) => {
        try {
          callbacks.onUpdated(JSON.parse(e.data) as DisruptionEvent);
        } catch {
          // ignore malformed SSE frame
        }
      });

      es.onerror = () => {
        // Serverless timeout or network disconnect -> close SSE and fall back to 10s polling
        closeAndPoll();
      };
    } catch {
      startPollingFallback();
    }

    return () => {
      closed = true;
      if (es) {
        es.close();
      }
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
      }
    };
  },
};
