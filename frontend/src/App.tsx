import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Building2,
  Loader2,
  ScrollText,
  Shield,
  Zap,
  LayoutList,
} from "lucide-react";
import { apiClient } from "./api/client";
import type {
  AuditLogEntry,
  DisruptionEvent,
  MetricsResponse,
  Supplier,
  Tenant,
} from "./types";
import { QueueSidebar, type QueueFilter } from "./components/QueueSidebar";
import { IncidentDetail } from "./components/IncidentDetail";
import { MetricsTab } from "./components/MetricsTab";
import { AuditLogDrawer } from "./components/AuditLogDrawer";

type ActiveTab = "triage" | "metrics" | "audit";

export const App: React.FC = () => {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [activeTenantId, setActiveTenantId] = useState<string>(
    "11111111-1111-4111-8111-111111111111"
  );
  const [activeTab, setActiveTab] = useState<ActiveTab>("triage");

  const [incidents, setIncidents] = useState<DisruptionEvent[]>([]);
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [metrics, setMetrics] = useState<MetricsResponse | null>(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [filter, setFilter] = useState<QueueFilter>("ALL");
  const [simulating, setSimulating] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3500);
  };

  const loadTenantData = useCallback(async (tenantId: string) => {
    try {
      const [inc, sups, met, logs] = await Promise.all([
        apiClient.getIncidents(tenantId),
        apiClient.getSuppliers(tenantId),
        apiClient.getMetrics(tenantId),
        apiClient.getAuditLogs(tenantId),
      ]);
      setIncidents(inc);
      setSuppliers(sups);
      setMetrics(met);
      setAuditLogs(logs);
      setSelectedId((prev) =>
        prev && inc.some((i) => i.id === prev) ? prev : inc[0]?.id ?? null
      );
    } catch (err) {
      console.error("Failed loading tenant data:", err);
    }
  }, []);

  // Load tenants on mount (auto-bootstrap fresh Neon DB if 0 tenants exist)
  useEffect(() => {
    apiClient
      .getTenants()
      .then(async (list) => {
        let resolvedList = list;
        if (resolvedList.length === 0) {
          await apiClient.bootstrapIfEmpty().catch(() => {});
          resolvedList = await apiClient.getTenants();
          loadTenantData(activeTenantId);
        }
        setTenants(resolvedList);
        if (
          resolvedList.length > 0 &&
          !resolvedList.some((t) => t.id === activeTenantId)
        ) {
          setActiveTenantId(resolvedList[0].id);
        }
      })
      .catch((err) => console.error("Failed loading tenants:", err));
  }, []);

  // Load tenant data & subscribe to live SSE with automatic 10s polling fallback
  useEffect(() => {
    setSelectedId(null);
    setIncidents([]);
    setSuppliers([]);
    setMetrics(null);
    setAuditLogs([]);

    loadTenantData(activeTenantId);

    const upsertEvent = (ev: DisruptionEvent) => {
      setIncidents((prev) => {
        const idx = prev.findIndex((item) => item.id === ev.id);
        const next =
          idx >= 0
            ? prev.map((item) => (item.id === ev.id ? ev : item))
            : [ev, ...prev];
        return next.sort((a, b) => b.revenue_at_risk_usd - a.revenue_at_risk_usd);
      });
    };

    const unsubscribe = apiClient.subscribeLiveUpdates(activeTenantId, {
      onCreated: (ev) => {
        upsertEvent(ev);
        setSelectedId(ev.id);
        apiClient.getMetrics(activeTenantId).then(setMetrics).catch(() => {});
        apiClient.getAuditLogs(activeTenantId).then(setAuditLogs).catch(() => {});
      },
      onUpdated: (ev) => {
        upsertEvent(ev);
        apiClient.getMetrics(activeTenantId).then(setMetrics).catch(() => {});
        apiClient.getAuditLogs(activeTenantId).then(setAuditLogs).catch(() => {});
      },
      onPollRefresh: () => {
        loadTenantData(activeTenantId);
      },
    });

    return () => {
      unsubscribe();
    };
  }, [activeTenantId, loadTenantData]);

  const handleSimulateChaos = async () => {
    setSimulating(true);
    try {
      const created = await apiClient.simulateRandom(activeTenantId);
      setIncidents((prev) => {
        const exists = prev.some((i) => i.id === created.id);
        const next = exists ? prev : [created, ...prev];
        return next.sort((a, b) => b.revenue_at_risk_usd - a.revenue_at_risk_usd);
      });
      setSelectedId(created.id);
      setActiveTab("triage");
      showToast(
        `Ingested ${created.severity} alert -> ${created.routing_decision.replace("_", " ")} (${created.processing_latency_ms}ms)`
      );
      apiClient.getMetrics(activeTenantId).then(setMetrics).catch(() => {});
      apiClient.getAuditLogs(activeTenantId).then(setAuditLogs).catch(() => {});
    } catch (err) {
      showToast(`Simulation error: ${(err as Error).message}`);
    } finally {
      setSimulating(false);
    }
  };

  const handleApprove = async (
    eventId: string,
    draftedEmail: string,
    optionId?: string
  ) => {
    setActionBusy(true);
    try {
      const updated = await apiClient.approveIncident(
        activeTenantId,
        eventId,
        draftedEmail,
        optionId
      );
      setIncidents((prev) =>
        prev.map((i) => (i.id === updated.id ? updated : i))
      );
      showToast("Approved & dispatched split-expedite PO update.");
      apiClient.getMetrics(activeTenantId).then(setMetrics).catch(() => {});
      apiClient.getAuditLogs(activeTenantId).then(setAuditLogs).catch(() => {});
    } finally {
      setActionBusy(false);
    }
  };

  const handleEditMapping = async (eventId: string, supplierId: string) => {
    setActionBusy(true);
    try {
      const updated = await apiClient.editMapping(
        activeTenantId,
        eventId,
        supplierId
      );
      setIncidents((prev) =>
        prev
          .map((i) => (i.id === updated.id ? updated : i))
          .sort((a, b) => b.revenue_at_risk_usd - a.revenue_at_risk_usd)
      );
      showToast("Supplier mapping overridden & blast radius recalculated.");
      apiClient.getMetrics(activeTenantId).then(setMetrics).catch(() => {});
      apiClient.getAuditLogs(activeTenantId).then(setAuditLogs).catch(() => {});
    } finally {
      setActionBusy(false);
    }
  };

  const handleDismiss = async (eventId: string) => {
    setActionBusy(true);
    try {
      const updated = await apiClient.dismissIncident(activeTenantId, eventId);
      setIncidents((prev) =>
        prev.map((i) => (i.id === updated.id ? updated : i))
      );
      showToast("Alert dismissed as false alarm.");
      apiClient.getMetrics(activeTenantId).then(setMetrics).catch(() => {});
      apiClient.getAuditLogs(activeTenantId).then(setAuditLogs).catch(() => {});
    } finally {
      setActionBusy(false);
    }
  };

  const filteredIncidents = incidents
    .filter((i) => (filter === "ALL" ? true : i.routing_decision === filter))
    .sort((a, b) => b.revenue_at_risk_usd - a.revenue_at_risk_usd);

  // Sync selectedId whenever filter or incidents change so selected detail always matches active tab
  useEffect(() => {
    if (filteredIncidents.length === 0) {
      if (selectedId !== null) setSelectedId(null);
      return;
    }
    if (!selectedId || !filteredIncidents.some((i) => i.id === selectedId)) {
      setSelectedId(filteredIncidents[0].id);
    }
  }, [filter, incidents, selectedId]);

  const selectedIncident =
    filteredIncidents.find((i) => i.id === selectedId) ?? null;

  return (
    <div className="relative h-screen w-screen flex flex-col text-primary overflow-hidden">
      {/* Subtle maziz.me Atmospheric Grain Overlay */}
      <div className="pointer-events-none fixed inset-0 z-0 site-grain" />

      {/* Top Floating Pill Glass Navigation Bar (64px on desktop, wraps cleanly on mobile) */}
      <div className="relative z-30 shrink-0 lg:h-16 flex items-center px-2.5 sm:px-3 py-2">
        <header className="glass-panel w-full mx-auto flex flex-wrap items-center justify-between gap-2.5 sm:gap-3 rounded-2xl lg:rounded-full px-3 sm:px-4 py-2 shadow-glass">
          {/* Brand + Tenant Switcher */}
          <div className="flex flex-wrap sm:flex-nowrap items-center gap-2.5 sm:gap-3 min-w-0 w-full sm:w-auto">
            <div className="flex items-center gap-2 shrink-0">
              <div className="w-8 h-8 rounded-full bg-[#2ee6d6]/12 border border-[#2ee6d6]/40 flex items-center justify-center shadow-accent-glow">
                <Shield className="w-4 h-4 text-accent" />
              </div>
              <div>
                <div className="font-display text-sm font-bold tracking-tight text-primary leading-none">
                  ChainGuard
                </div>
                <div className="font-mono text-[9.5px] text-accent/80 uppercase tracking-[0.16em] mt-0.5">
                  Exception Engine
                </div>
              </div>
            </div>

            <div className="hidden sm:block h-5 w-px bg-border-default" />

            {/* Tenant Switcher */}
            <div className="flex items-center gap-1.5 min-w-0 flex-1 sm:flex-initial">
              <Building2 className="w-3.5 h-3.5 text-secondary shrink-0 hidden sm:block" />
              <select
                aria-label="Active Tenant"
                value={activeTenantId}
                onChange={(e) => setActiveTenantId(e.target.value)}
                className="w-full sm:w-auto max-w-full sm:max-w-[265px] truncate rounded-full border border-border-default bg-[#0c121c] px-3 py-1.5 text-xs font-medium text-primary hover:border-border-elevated focus:outline-none focus:border-accent transition-colors"
              >
                {tenants.length > 0 ? (
                  tenants.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))
                ) : (
                  <>
                    <option value="11111111-1111-4111-8111-111111111111">
                      Apex Electronics Manufacturing
                    </option>
                    <option value="22222222-2222-4222-8222-222222222222">
                      Nordic MedTech Systems
                    </option>
                  </>
                )}
              </select>
            </div>
          </div>

          {/* Center Nav Links (maziz.me monospace uppercase tracking-[0.16em]) */}
          <nav className="flex items-center gap-1 overflow-x-auto max-w-full">
            <button
              type="button"
              onClick={() => setActiveTab("triage")}
              className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 sm:px-3.5 py-1.5 font-mono text-[10px] sm:text-[11px] uppercase tracking-[0.14em] sm:tracking-[0.16em] transition-all ${
                activeTab === "triage"
                  ? "bg-accent/12 text-accent border border-accent/35"
                  : "text-secondary hover:text-primary border border-transparent"
              }`}
            >
              <LayoutList className="w-3.5 h-3.5 shrink-0" />
              <span>Triage</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("metrics")}
              className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 sm:px-3.5 py-1.5 font-mono text-[10px] sm:text-[11px] uppercase tracking-[0.14em] sm:tracking-[0.16em] transition-all ${
                activeTab === "metrics"
                  ? "bg-accent/12 text-accent border border-accent/35"
                  : "text-secondary hover:text-primary border border-transparent"
              }`}
            >
              <Activity className="w-3.5 h-3.5 shrink-0" />
              <span>Economics</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("audit")}
              className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 sm:px-3.5 py-1.5 font-mono text-[10px] sm:text-[11px] uppercase tracking-[0.14em] sm:tracking-[0.16em] transition-all ${
                activeTab === "audit"
                  ? "bg-accent/12 text-accent border border-accent/35"
                  : "text-secondary hover:text-primary border border-transparent"
              }`}
            >
              <ScrollText className="w-3.5 h-3.5 shrink-0" />
              <span>Audit Log</span>
            </button>
          </nav>

          {/* Primary Gold Pill CTA (maziz.me signature gold CTA) */}
          <button
            type="button"
            disabled={simulating}
            onClick={handleSimulateChaos}
            className="inline-flex items-center justify-center gap-2 rounded-full bg-gold hover:bg-gold-hover disabled:opacity-50 px-3.5 sm:px-4 py-1.5 sm:py-2 text-xs font-semibold text-base shadow-gold-glow transition-all whitespace-nowrap w-full sm:w-auto"
          >
            {simulating ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Zap className="w-3.5 h-3.5" />
            )}
            Simulate Incoming Chaos
          </button>
        </header>
      </div>

      {/* Toast Notification */}
      {toast && (
        <div className="fixed top-20 right-4 z-50 rounded-full glass-panel border-accent/40 px-4 py-2 font-mono text-xs text-primary shadow-glass">
          {toast}
        </div>
      )}

      {/* Main Content Workspace locked to viewport height below navbar */}
      <main className="relative z-10 flex-1 min-h-0 lg:h-[calc(100vh-64px)] flex flex-col lg:flex-row overflow-hidden border-t border-border-default/70">
        {activeTab === "triage" && (
          <>
            <QueueSidebar
              incidents={incidents}
              selectedId={selectedIncident?.id ?? null}
              filter={filter}
              onFilterChange={setFilter}
              onSelect={setSelectedId}
            />
            <IncidentDetail
              incident={selectedIncident}
              suppliers={suppliers}
              busy={actionBusy}
              onApprove={handleApprove}
              onEditMapping={handleEditMapping}
              onDismiss={handleDismiss}
            />
          </>
        )}

        {activeTab === "metrics" && <MetricsTab metrics={metrics} />}

        {activeTab === "audit" && (
          <AuditLogDrawer
            logs={auditLogs}
            onSelectEvent={(eventId) => {
              setSelectedId(eventId);
              setActiveTab("triage");
            }}
          />
        )}
      </main>
    </div>
  );
};

export default App;
