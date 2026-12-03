import { Icon, type IconName } from "@/components/ui";
import type { EvidencePayload } from "@/types";

interface Tile {
  icon: IconName;
  label: string;
  value: string;
  detail: string;
  bad: boolean;
}

/** Four counters summarising what the investigation layer collected. Hidden when no evidence (history view). */
export function EvidenceSummary({ evidence }: { evidence: EvidencePayload }) {
  const pods = evidence.pods;
  if (!pods || pods.total_pods == null) return null;

  const unhealthyPods = pods.problematic_count ?? 0;
  const warnings = evidence.events?.total_warning_groups ?? 0;
  const badDeployments = evidence.deployments?.unhealthy_count ?? 0;
  const serviceIssues = evidence.network?.service_issues?.length ?? 0;

  const tiles: Tile[] = [
    {
      icon: "pods",
      label: "Pods",
      value: unhealthyPods ? `${unhealthyPods} unhealthy` : "All healthy",
      detail: `${pods.total_pods} total`,
      bad: unhealthyPods > 0,
    },
    {
      icon: "events",
      label: "Warning events",
      value: warnings ? `${warnings} group${warnings === 1 ? "" : "s"}` : "None",
      detail: "grouped by object + reason",
      bad: warnings > 0,
    },
    {
      icon: "deployments",
      label: "Deployments",
      value: badDeployments ? `${badDeployments} unhealthy` : "All available",
      detail: `${evidence.deployments?.total_deployments ?? 0} total`,
      bad: badDeployments > 0,
    },
    {
      icon: "network",
      label: "Services",
      value: serviceIssues ? `${serviceIssues} issue${serviceIssues === 1 ? "" : "s"}` : "No issues",
      detail: `${evidence.network?.total_services ?? 0} checked`,
      bad: serviceIssues > 0,
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {tiles.map((t) => (
        <div key={t.label} className="rounded-lg border border-navy-100 bg-white px-3.5 py-3">
          <p className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
            <Icon name={t.icon} className="h-3.5 w-3.5" />
            {t.label}
          </p>
          <p className={`mt-1 text-sm font-semibold ${t.bad ? "text-red-700" : "text-sage-700"}`}>{t.value}</p>
          <p className="text-xs text-slate-400">{t.detail}</p>
        </div>
      ))}
    </div>
  );
}
