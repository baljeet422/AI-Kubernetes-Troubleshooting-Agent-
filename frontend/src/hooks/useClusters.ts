"use client";

import { useQuery } from "@tanstack/react-query";

import {
  fetchClusterHealth,
  fetchClusters,
  fetchConfig,
  fetchHistory,
  fetchNamespaces,
  fetchProviders,
} from "@/services/api";

/** Where a cluster can come from (cloud, local, URL + token, kubeconfig) and what to ask for each. */
export function useProviders() {
  return useQuery({ queryKey: ["providers"], queryFn: fetchProviders, retry: 1, staleTime: 60_000 });
}

export function useBackendConfig() {
  return useQuery({ queryKey: ["config"], queryFn: fetchConfig, retry: 1 });
}

export function useClusters(enabled = true) {
  return useQuery({ queryKey: ["clusters"], queryFn: fetchClusters, enabled, retry: false });
}

export function useClusterHealth(enabled = true) {
  return useQuery({
    queryKey: ["clusters", "health"],
    queryFn: fetchClusterHealth,
    enabled,
    retry: false,
    refetchInterval: 60_000,
  });
}

export function useNamespaces(context: string | null) {
  return useQuery({
    queryKey: ["namespaces", context],
    queryFn: () => fetchNamespaces(context as string),
    enabled: !!context,
    retry: false,
  });
}

export function useHistory(enabled = true) {
  return useQuery({ queryKey: ["history"], queryFn: () => fetchHistory(15), enabled, retry: false });
}
