export type StepStatus = "pending" | "running" | "done" | "failed" | "skipped";

export interface InvestigationStep {
  step: string;
  label: string;
  status: StepStatus;
  message: string;
}

export interface Cluster {
  name: string;
  cluster: string;
  user: string;
  namespace: string;
  server: string;
  is_current: boolean;
}

export interface ClusterHealth {
  name: string;
  status: "reachable" | "unreachable" | "unauthorized";
  server_version: string | null;
  error: string | null;
}

export interface AffectedResource {
  kind: string;
  name: string;
  namespace: string;
}

export interface Signal {
  category: string;
  label: string;
  resource: AffectedResource;
  sources: string[];
  pods: string[];
}

/** Subset of the evidence payload returned by POST /investigate that the UI displays. */
export interface EvidencePayload {
  cluster?: { context: string; namespace: string; server_version: string | null };
  pods?: { total_pods?: number; healthy_pods?: number; problematic_count?: number };
  logs?: { pods?: unknown[] };
  events?: { total_warning_groups?: number };
  deployments?: { total_deployments?: number; unhealthy_count?: number };
  network?: { total_services?: number; service_issues?: unknown[] };
  collection_errors?: { section: string; error: string }[];
  duration_ms?: number;
  [section: string]: unknown;
}

export interface Diagnosis {
  issue_detected: boolean;
  root_cause: string;
  category: string;
  category_label: string;
  explanation: string;
  evidence: string[];
  fix: string;
  kubectl_command: string | null;
  kubectl_commands: string[];
  yaml_patch: string | null;
  prevention: string;
  confidence: number;
  confidence_level: "high" | "medium" | "low";
  confidence_reasoning: string[];
  affected_resources: AffectedResource[];
  secondary_issues: string[];
  signals?: Signal[];
  source: "ai" | "rule_based" | "healthy";
  model: string | null;
  warnings: string[];
}

export interface InvestigateResponse {
  status: "success";
  investigation_id: string;
  context: string;
  namespace: string;
  result: "healthy" | "issue_found";
  duration_ms: number;
  diagnosis: Diagnosis;
  steps: InvestigationStep[];
  investigation: EvidencePayload;
}

export interface HistoryItem {
  id: string;
  created_at: string;
  cluster_context: string;
  namespace: string;
  status: "healthy" | "issue_found" | "failed";
  root_cause: string | null;
  category: string | null;
  confidence: number | null;
  duration_ms: number | null;
  diagnosis?: Diagnosis | null;
}

export interface ApiError {
  code: string;
  title: string;
  message: string;
  hints: string[];
}

export interface ProviderField {
  name: string;
  label: string;
  type: "text" | "password" | "textarea" | "checkbox";
  required: boolean;
  placeholder: string;
  help: string;
  default: string | boolean | null;
  allow_upload: boolean;
}

export interface ClusterProvider {
  id: string;
  label: string;
  group: string;
  description: string;
  command_template: string;
  requires_cli: string | null;
  cli_available: boolean;
  install_hint: string;
  asks_display_name: boolean;
  fields: ProviderField[];
}

export interface ProvidersResponse {
  management_enabled: boolean;
  kubeconfig_target: string;
  providers: ClusterProvider[];
}

export interface AddClusterRequest {
  provider: string;
  values: Record<string, string | boolean>;
  context_name?: string | null;
  replace_existing?: boolean;
}

export interface AddClusterResult {
  message: string;
  added: ClusterHealth[];
  replaced: string[];
  warnings: string[];
  command: string;
  backup: string | null;
  kubeconfig: string;
}

export interface BackendConfig {
  service: string;
  auth_mode: "insforge" | "local";
  ai_enabled: boolean;
  model: string | null;
}

export interface AppUser {
  id: string;
  email: string;
  name?: string;
}
