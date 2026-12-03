import { Card, Icon, type IconName } from "@/components/ui";

const CHECKS: { icon: IconName; title: string; text: string }[] = [
  { icon: "pods", title: "Pods", text: "CrashLoopBackOff, ImagePullBackOff, OOMKilled, Pending, not ready" },
  { icon: "logs", title: "Logs", text: "Exceptions, missing env vars, connection and DNS failures" },
  { icon: "events", title: "Events", text: "FailedScheduling, BackOff, FailedMount, Unhealthy probes" },
  { icon: "deployments", title: "Deployments", text: "Unavailable replicas and failed rollouts" },
  { icon: "network", title: "Networking", text: "Selector mismatch, missing endpoints, CoreDNS health" },
  { icon: "ai", title: "AI reasoning", text: "Correlates everything into one root cause and a fix" },
];

export function EmptyState({ cluster }: { cluster: string | null }) {
  return (
    <Card className="p-6">
      <h3 className="font-semibold text-navy-900">{cluster ? `Ready to investigate ${cluster}` : "Pick a cluster to begin"}</h3>
      <p className="mt-1 text-sm text-slate-500">
        The agent only runs read-only kubectl commands. Here is what it checks:
      </p>
      <ul className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {CHECKS.map((c) => (
          <li key={c.title} className="flex gap-3 rounded-lg border border-navy-50 bg-sage-50/60 p-3">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-white text-navy-600 ring-1 ring-navy-100">
              <Icon name={c.icon} className="h-4 w-4" />
            </span>
            <span>
              <span className="block text-sm font-medium text-navy-800">{c.title}</span>
              <span className="block text-xs leading-snug text-slate-500">{c.text}</span>
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
