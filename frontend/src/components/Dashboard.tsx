"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { AddClusterDialog } from "@/components/AddClusterDialog";
import { ClusterPanel } from "@/components/ClusterPanel";
import { DiagnosisCard } from "@/components/DiagnosisCard";
import { EmptyState } from "@/components/EmptyState";
import { ErrorAlert } from "@/components/ErrorAlert";
import { Header } from "@/components/Header";
import { HistoryTable } from "@/components/HistoryTable";
import { InvestigationProgress } from "@/components/InvestigationProgress";
import { Dot, Icon, Spinner, type Tone } from "@/components/ui";
import { useAuth } from "@/hooks/useAuth";
import { useBackendConfig, useClusterHealth, useClusters, useNamespaces } from "@/hooks/useClusters";
import { useInvestigation } from "@/hooks/useInvestigation";
import { fetchInvestigation, toApiError } from "@/services/api";
import type { ApiError, HistoryItem } from "@/types";

export function Dashboard() {
  const router = useRouter();
  const { user, loading, mode } = useAuth();
  const authed = mode === "local" || !!user;

  useEffect(() => {
    if (mode === "insforge" && !loading && !user) router.replace("/login");
  }, [mode, loading, user, router]);

  if (!authed) {
    return (
      <div className="flex flex-1 items-center justify-center gap-2 text-sm text-slate-500">
        <Spinner /> Loading session…
      </div>
    );
  }
  return <DashboardContent />;
}

const HEALTH_TONE: Record<string, { tone: Tone; text: string }> = {
  reachable: { tone: "green", text: "Reachable" },
  unreachable: { tone: "red", text: "Unreachable" },
  unauthorized: { tone: "amber", text: "Credentials expired" },
};

function DashboardContent() {
  const config = useBackendConfig();
  const clusters = useClusters();
  const health = useClusterHealth(clusters.isSuccess && (clusters.data?.clusters.length ?? 0) > 0);
  const [picked, setPicked] = useState<string | null>(null);
  // Default selection: the kubeconfig current-context
  const selected = picked ?? (clusters.data?.current_context || clusters.data?.clusters[0]?.name || null);
  const [namespace, setNamespace] = useState<string>("");
  const [adding, setAdding] = useState(false);
  const [historyError, setHistoryError] = useState<ApiError | null>(null);
  const namespaces = useNamespaces(selected);
  const { state, steps, result, error, target, liveSource, run, investigate, showFromHistory } = useInvestigation();
  const running = state === "running";

  const selectedCluster = clusters.data?.clusters.find((c) => c.name === selected);
  const selectedHealth = health.data?.find((h) => h.name === selected);
  const healthInfo = selectedHealth ? HEALTH_TONE[selectedHealth.status] : { tone: "slate" as Tone, text: "Checking…" };

  const selectCluster = (name: string) => {
    if (name !== selected) setNamespace("");
    setPicked(name);
  };

  const start = (context: string | null, ns: string | null) => {
    if (!context || running) return;
    setHistoryError(null);
    void investigate(context, ns);
  };

  const openHistory = async (item: HistoryItem) => {
    if (running) return;
    try {
      const full = await fetchInvestigation(item.id);
      if (!full.diagnosis) return;
      showFromHistory({
        status: "success",
        investigation_id: full.id,
        context: full.cluster_context,
        namespace: full.namespace,
        result: full.status === "healthy" ? "healthy" : "issue_found",
        duration_ms: full.duration_ms ?? 0,
        diagnosis: full.diagnosis,
        steps: [],
        investigation: {},
      });
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      setHistoryError(toApiError(err));
    }
  };

  const systemStatus = config.isError ? "Backend offline" : running ? "Investigating..." : "Ready";
  // This text sits on the navy panel, so it uses the light shades
  const statusClass = config.isError ? "text-red-300" : running ? "text-sage-200" : "text-sage-300";
  const showProgress = state !== "idle" && run !== null;

  return (
    <>
      <Header />
      <main className="mx-auto w-full max-w-7xl flex-1 space-y-6 px-4 py-6 sm:px-6">
        <div className="grid items-start gap-6 lg:grid-cols-[300px_minmax(0,1fr)]">
          <aside className="lg:sticky lg:top-20">
            <ClusterPanel
              selected={selected}
              onSelect={selectCluster}
              onInvestigate={(c) => start(c, null)}
              onAddCluster={() => setAdding(true)}
              disabled={running}
            />
          </aside>

          <div className="min-w-0 space-y-4">
            {/* Control bar */}
            <section className="relative overflow-hidden rounded-xl bg-linear-to-br from-navy-900 to-navy-800 p-5 text-white shadow-sm ring-1 ring-navy-700">
              <div className="pointer-events-none absolute -top-16 -right-16 h-48 w-48 rounded-full bg-sage-300/15 blur-3xl" aria-hidden="true" />
              <div className="relative flex flex-wrap items-end justify-between gap-4">
                <div className="min-w-0">
                  <p className="text-xs font-semibold tracking-wide text-sage-300 uppercase">Target cluster</p>
                  <h2 className="mt-0.5 truncate text-xl font-semibold tracking-tight text-white">{selected ?? "No cluster selected"}</h2>
                  {selected && (
                    <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-navy-200">
                      <span className="inline-flex items-center gap-1.5">
                        <Dot tone={healthInfo.tone} pulse={!selectedHealth} />
                        {healthInfo.text}
                        {selectedHealth?.server_version && ` · ${selectedHealth.server_version}`}
                      </span>
                      {selectedCluster?.server && <span className="truncate font-mono">{selectedCluster.server}</span>}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-end gap-3">
                  <label className="text-sm">
                    <span className="mb-1 block text-xs font-medium text-navy-200">Namespace</span>
                    <select
                      value={namespace}
                      onChange={(e) => setNamespace(e.target.value)}
                      disabled={!selected || running}
                      className="h-10 min-w-48 rounded-lg border border-navy-600 bg-navy-950/60 px-3 text-white shadow-sm focus:border-sage-300 focus:ring-2 focus:ring-sage-300/30 focus:outline-none disabled:opacity-60 [&>option]:bg-white [&>option]:text-navy-900"
                    >
                      <option value="">All namespaces</option>
                      {(namespaces.data ?? []).map((ns) => (
                        <option key={ns} value={ns}>{ns}</option>
                      ))}
                    </select>
                  </label>
                  <button
                    type="button"
                    onClick={() => start(selected, namespace || null)}
                    disabled={!selected || running}
                    className="inline-flex h-10 items-center gap-2 rounded-lg bg-sage-300 px-5 text-sm font-semibold text-navy-950 shadow-sm transition hover:bg-sage-200 focus-visible:ring-2 focus-visible:ring-sage-200/70 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {running ? <Spinner className="h-4 w-4" /> : <Icon name="play" className="h-4 w-4 fill-current" />}
                    {running ? "Investigating..." : "Investigate Cluster"}
                  </button>
                </div>
              </div>
              <p className="relative mt-4 border-t border-navy-700 pt-3 text-xs text-navy-200">
                System Status: <span className={`font-semibold ${statusClass}`}>{systemStatus}</span>
              </p>
            </section>

            {showProgress && (
              <InvestigationProgress
                key={`progress-${run.id}`}
                steps={steps}
                running={running}
                liveSource={liveSource}
                target={target}
                startedAt={run.startedAt}
                durationMs={result?.duration_ms ?? null}
              />
            )}
            {error && <ErrorAlert error={error} />}
            {historyError && <ErrorAlert error={historyError} />}
            {result && (
              <DiagnosisCard
                key={`diagnosis-${result.investigation_id}`}
                diagnosis={result.diagnosis}
                context={result.context}
                namespace={result.namespace}
                evidence={result.investigation}
                durationMs={result.duration_ms}
              />
            )}
            {state === "idle" && !result && <EmptyState cluster={selected} />}
          </div>
        </div>

        <HistoryTable onOpen={(item) => void openHistory(item)} activeId={result?.investigation_id ?? null} />
      </main>
      {adding && (
        <AddClusterDialog
          onClose={() => setAdding(false)}
          onAdded={(name) => {
            setPicked(name);
            setNamespace("");
          }}
        />
      )}
    </>
  );
}
