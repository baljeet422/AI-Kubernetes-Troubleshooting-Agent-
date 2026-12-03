import type { Tone } from "@/components/ui";

/** Same labels as backend/app/ai/categories.py, used where only the category key is stored (history). */
export const CATEGORY_LABELS: Record<string, string> = {
  missing_env: "Missing environment variable",
  config_error: "Missing Secret / ConfigMap",
  crash_loop: "CrashLoopBackOff",
  image_pull: "ImagePullBackOff",
  oom_killed: "OOMKilled",
  pending: "Pending pods",
  resource_exhaustion: "Resource exhaustion",
  rollout_failure: "Rollout failure",
  selector_mismatch: "Service selector mismatch",
  no_endpoints: "Service has no endpoints",
  dns_failure: "DNS resolution",
  probe_failure: "Probe failure",
  connection_failure: "Connection failure",
  port_mismatch: "Service port mismatch",
  storage: "Volume / storage",
  healthy: "Healthy",
  other: "Other",
};

export function categoryLabel(category: string | null | undefined): string {
  if (!category) return "—";
  return CATEGORY_LABELS[category] ?? category.replace(/_/g, " ");
}

/** Colour by how urgent the problem usually is. */
export function categoryTone(category: string | null | undefined): Tone {
  switch (category) {
    case "healthy":
      return "green";
    case "oom_killed":
    case "image_pull":
    case "missing_env":
    case "config_error":
    case "crash_loop":
    case "resource_exhaustion":
    case "storage":
      return "red";
    case undefined:
    case null:
      return "slate";
    default:
      return "amber";
  }
}

export function confidenceTone(score: number): Tone {
  if (score >= 80) return "green";
  if (score >= 55) return "amber";
  return "red";
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms == null) return "—";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  return s < 60 ? `${s.toFixed(1)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}

export function formatTimestamp(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

const SOURCE_LABELS: Record<string, string> = {
  pod_state: "Pod state",
  logs: "Logs",
  events: "Events",
  restart_count: "Restarts",
  deployment: "Deployment",
  network: "Network",
};

export function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? source;
}
