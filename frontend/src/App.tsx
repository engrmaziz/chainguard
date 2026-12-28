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
    // Clear previous tenant state immediately so stale incidents never flash across tenants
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

  const selectedIncident =
    incidents.find((i) => i.id === selectedId) || incidents[0] || null;

  return (
    <div className="h-screen w-screen flex flex-col bg-zinc-950 text-zinc-100 overflow-hidden">
      {/* Top Enterprise Header */}
      <header className="h-14 shrink-0 border-b border-zinc-800 bg-zinc-950 px-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-indigo-600/20 border border-indigo-500/40 flex items-center justify-center">
              <Shield className="w-4 h-4 text-indigo-400" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-zinc-100 leading-none">
                ChainGuard
              </div>
              <div className="text-[10px] font-mono text-zinc-500 uppercase tracking-wider">
                Exception Resolution Engine
              </div>
            </div>
          </div>

          <div className="h-6 w-px bg-zinc-800" />

          {/* Tenant Switcher */}
          <div className="flex items-center gap-1.5">
            <Building2 className="w-3.5 h-3.5 text-zinc-500" />
            <select
              aria-label="Active Tenant"
              value={activeTenantId}
              onChange={(e) => setActiveTenantId(e.target.value)}
              className="rounded-md border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs font-medium text-zinc-200 focus:outline-none focus:border-indigo-500"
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

        {/* View Tabs */}
        <nav className="flex items-center gap-1 rounded-lg bg-zinc-900 p-1 border border-zinc-800">
          <button
            type="button"
            onClick={() => setActiveTab("triage")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition-colors ${
              activeTab === "triage"
                ? "bg-zinc-800 text-zinc-100"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <LayoutList className="w-3.5 h-3.5" />
            Triage Queue
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("metrics")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition-colors ${
              activeTab === "metrics"
                ? "bg-zinc-800 text-zinc-100"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <Activity className="w-3.5 h-3.5" />
            Eval &amp; Unit Economics
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("audit")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition-colors ${
              activeTab === "audit"
                ? "bg-zinc-800 text-zinc-100"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <ScrollText className="w-3.5 h-3.5" />
            Audit Log
          </button>
        </nav>

        {/* Primary CTA */}
        <button
          type="button"
          disabled={simulating}
          onClick={handleSimulateChaos}
          className="inline-flex items-center gap-2 rounded-md bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition-colors"
        >
          {simulating ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Zap className="w-3.5 h-3.5" />
          )}
          Simulate Incoming Chaos
        </button>
      </header>

      {/* Toast Notification */}
      {toast && (
        <div className="fixed top-16 right-4 z-50 rounded-md border border-indigo-500/40 bg-zinc-900/95 px-4 py-2.5 text-xs text-zinc-100 shadow-2xl">
          {toast}
        </div>
      )}

      {/* Main Content Area */}
      <main className="flex-1 flex overflow-hidden">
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
