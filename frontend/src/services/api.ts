import axios, { AxiosError } from "axios";

import { getAccessToken } from "@/services/insforge";
import type {
  AddClusterRequest,
  AddClusterResult,
  ApiError,
  BackendConfig,
  Cluster,
  ClusterHealth,
  HistoryItem,
  InvestigateResponse,
  InvestigationStep,
  ProvidersResponse,
} from "@/types";

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

// Investigations can take a while (kubectl + LLM), so allow up to 3 minutes.
const INVESTIGATION_TIMEOUT_MS = 180_000;

export const api = axios.create({ baseURL: API_BASE_URL, timeout: 30_000 });

api.interceptors.request.use(async (config) => {
  const token = await getAccessToken();
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

/** Turn any error into a friendly { title, message, hints } object - never a stack trace. */
export function toApiError(err: unknown): ApiError {
  if (axios.isAxiosError(err)) {
    const e = err as AxiosError<{ error?: ApiError }>;
    if (e.code === "ECONNABORTED" || e.code === "ETIMEDOUT") {
      return {
        code: "timeout",
        title: "Investigation timed out",
        message: "The backend did not answer in time.",
        hints: ["The cluster or the AI model may be slow - try again", "Try a single namespace instead of all"],
      };
    }
    if (!e.response) {
      return {
        code: "backend_unreachable",
        title: "Cannot reach the backend",
        message: `No response from ${API_BASE_URL}.`,
        hints: ["Is the FastAPI backend running on port 8000?", "Check NEXT_PUBLIC_API_BASE_URL"],
      };
    }
    const body = e.response.data?.error;
    if (body?.title) return { ...body, hints: body.hints ?? [] };
    return {
      code: `http_${e.response.status}`,
      title: "Request failed",
      message: `The backend returned HTTP ${e.response.status}.`,
      hints: [],
    };
  }
  const message = err instanceof Error ? err.message : String(err);
  return { code: "unknown", title: "Something went wrong", message, hints: [] };
}

export async function fetchConfig(): Promise<BackendConfig> {
  return (await api.get<BackendConfig>("/config")).data;
}

export async function fetchClusters(): Promise<{ current_context: string; kubeconfig: string; clusters: Cluster[] }> {
  return (await api.get("/clusters")).data;
}

export async function fetchClusterHealth(): Promise<ClusterHealth[]> {
  return (await api.get("/clusters/health", { timeout: 60_000 })).data.clusters;
}

export async function fetchProviders(): Promise<ProvidersResponse> {
  return (await api.get<ProvidersResponse>("/clusters/providers")).data;
}

/** Runs the matching command on the backend machine. Cloud CLIs can be slow, so allow 2 minutes. */
export async function addCluster(body: AddClusterRequest): Promise<AddClusterResult> {
  return (await api.post<AddClusterResult>("/clusters/add", body, { timeout: 120_000 })).data;
}

export async function fetchNamespaces(context: string): Promise<string[]> {
  return (await api.get("/clusters/namespaces", { params: { context } })).data.namespaces;
}

export async function runInvestigation(body: {
  context: string;
  namespace?: string | null;
  investigation_id: string;
}): Promise<InvestigateResponse> {
  const res = await api.post<InvestigateResponse>("/investigate", body, { timeout: INVESTIGATION_TIMEOUT_MS });
  if (!res.data || !res.data.diagnosis) {
    throw new Error("The backend returned an empty response");
  }
  return res.data;
}

export async function fetchProgress(id: string): Promise<{ steps: InvestigationStep[]; done: boolean }> {
  return (await api.get(`/investigations/${id}/progress`)).data;
}

export async function fetchHistory(limit = 20): Promise<HistoryItem[]> {
  return (await api.get("/investigations", { params: { limit } })).data.investigations;
}

export async function fetchInvestigation(id: string): Promise<HistoryItem> {
  return (await api.get(`/investigations/${id}`)).data.investigation;
}
