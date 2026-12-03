"use client";

import { ErrorAlert } from "@/components/ErrorAlert";
import { Card, Dot, Icon, type Tone } from "@/components/ui";
import { useClusterHealth, useClusters, useProviders } from "@/hooks/useClusters";
import { toApiError } from "@/services/api";
import type { ClusterHealth } from "@/types";

interface Props {
  selected: string | null;
  onSelect: (context: string) => void;
  onInvestigate: (context: string) => void;
  onAddCluster: () => void;
  disabled: boolean;
}

const STATUS: Record<ClusterHealth["status"] | "checking", { tone: Tone; text: string }> = {
  reachable: { tone: "green", text: "Reachable" },
  unreachable: { tone: "red", text: "Unreachable" },
  unauthorized: { tone: "amber", text: "Credentials expired" },
  checking: { tone: "slate", text: "Checking…" },
};

function AddButton({ onClick, label }: { onClick: () => void; label: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="mt-3 inline-flex w-full items-center justify-center gap-2 rounded-lg bg-navy-800 px-3 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-navy-900"
    >
      <Icon name="plus" className="h-4 w-4" />
      {label}
    </button>
  );
}

export function ClusterPanel({ selected, onSelect, onInvestigate, onAddCluster, disabled }: Props) {
  const clusters = useClusters();
  const health = useClusterHealth(clusters.isSuccess && (clusters.data?.clusters.length ?? 0) > 0);
  const providers = useProviders();
  const healthByName = new Map((health.data ?? []).map((h) => [h.name, h]));
  const count = clusters.data?.clusters.length ?? 0;
  const refreshing = clusters.isFetching || health.isFetching;
  const canAdd = providers.data ? providers.data.management_enabled : true;
  const clusterError = clusters.isError ? toApiError(clusters.error) : null;

  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between border-b border-navy-50 px-4 py-3">
        <div>
          <h2 className="text-sm font-semibold text-navy-900">Clusters</h2>
          <p className="text-xs text-slate-500">
            {clusters.data ? `${count} context${count === 1 ? "" : "s"} in kubeconfig` : "From your kubeconfig"}
          </p>
        </div>
        <div className="flex items-center gap-1">
          {canAdd && (
            <button
              type="button"
              aria-label="Add cluster"
              onClick={onAddCluster}
              className="inline-flex items-center gap-1 rounded-md bg-sage-50 px-2 py-1.5 text-xs font-semibold text-navy-700 transition hover:bg-sage-100"
            >
              <Icon name="plus" className="h-3.5 w-3.5" />
              Add
            </button>
          )}
          <button
            type="button"
            aria-label="Refresh clusters"
            title="Refresh"
            onClick={() => {
              void clusters.refetch();
              void health.refetch();
            }}
            className="rounded-md p-1.5 text-slate-500 transition hover:bg-sage-100 hover:text-navy-900"
          >
            <Icon name="refresh" className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      <div className="p-3">
        {clusters.isLoading && (
          <div className="space-y-2">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-16 animate-pulse rounded-lg bg-sage-100" />
            ))}
          </div>
        )}
        {clusterError && <ErrorAlert error={clusterError} compact />}
        {clusterError?.code === "kubeconfig_missing" && canAdd && (
          <AddButton onClick={onAddCluster} label="Add your first cluster" />
        )}
        {clusters.data && count === 0 && (
          <>
            <p className="px-1 py-4 text-center text-sm text-slate-500">No clusters found in your kubeconfig.</p>
            {canAdd && <AddButton onClick={onAddCluster} label="Add your first cluster" />}
          </>
        )}

        {clusters.data && count > 0 && (
          <ul className="space-y-1.5">
            {clusters.data.clusters.map((c) => {
              const h = healthByName.get(c.name);
              const status = STATUS[h?.status ?? "checking"];
              const isSelected = selected === c.name;
              return (
                <li key={c.name}>
                  <div
                    className={`group flex items-center gap-2 rounded-lg border p-2.5 transition ${
                      isSelected
                        ? "border-sage-400 bg-sage-50/70 ring-1 ring-sage-400"
                        : "border-transparent hover:border-navy-100 hover:bg-sage-50"
                    }`}
                  >
                    <button
                      type="button"
                      aria-pressed={isSelected}
                      aria-label={`Select cluster ${c.name}`}
                      onClick={() => onSelect(c.name)}
                      className="flex min-w-0 flex-1 items-start gap-2.5 text-left"
                    >
                      <span
                        className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-md ${
                          isSelected ? "bg-navy-800 text-white" : "bg-sage-100 text-slate-500"
                        }`}
                      >
                        <Icon name="server" className="h-4 w-4" />
                      </span>
                      <span className="min-w-0">
                        <span className="block text-sm leading-snug font-medium break-all text-navy-900" title={c.name}>
                          {c.name}
                        </span>
                        <span className="block truncate text-xs text-slate-500" title={c.server}>
                          {c.server || c.cluster}
                        </span>
                        <span className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-slate-600" title={h?.error ?? ""}>
                          <Dot tone={status.tone} pulse={!h} />
                          {status.text}
                          {h?.server_version && <span className="text-slate-400">· {h.server_version}</span>}
                          {c.is_current && (
                            <span className="rounded bg-navy-100/70 px-1 py-px text-[10px] font-semibold tracking-wide text-slate-600 uppercase">
                              current
                            </span>
                          )}
                        </span>
                      </span>
                    </button>
                    <button
                      type="button"
                      disabled={disabled}
                      aria-label={`Investigate cluster ${c.name}`}
                      title="Investigate this cluster"
                      onClick={() => {
                        onSelect(c.name);
                        onInvestigate(c.name);
                      }}
                      className="shrink-0 rounded-md bg-navy-950 p-2 text-white transition hover:bg-navy-800 disabled:cursor-not-allowed disabled:opacity-30"
                    >
                      <Icon name="play" className="h-3.5 w-3.5 fill-current" />
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {clusters.data && (
        <p className="truncate border-t border-navy-50 px-4 py-2 font-mono text-[11px] text-slate-400" title={clusters.data.kubeconfig}>
          {clusters.data.kubeconfig}
        </p>
      )}
    </Card>
  );
}
