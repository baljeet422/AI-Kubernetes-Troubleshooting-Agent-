"use client";

import { ErrorAlert } from "@/components/ErrorAlert";
import { Badge, Card, Icon, type Tone } from "@/components/ui";
import { useHistory } from "@/hooks/useClusters";
import { categoryLabel, categoryTone, confidenceTone, formatDuration, formatTimestamp } from "@/lib/format";
import { toApiError } from "@/services/api";
import type { HistoryItem } from "@/types";

const STATUS: Record<HistoryItem["status"], { tone: Tone; text: string }> = {
  issue_found: { tone: "red", text: "Issue found" },
  healthy: { tone: "green", text: "Healthy" },
  failed: { tone: "slate", text: "Failed" },
};

const BAR = { green: "bg-sage-500", amber: "bg-amber-500", red: "bg-red-500" } as Record<string, string>;

export function HistoryTable({ onOpen, activeId }: { onOpen: (item: HistoryItem) => void; activeId: string | null }) {
  const { data, isLoading, isError, error, isFetching } = useHistory();

  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between border-b border-navy-50 px-5 py-3">
        <div className="flex items-center gap-2">
          <Icon name="clock" className="h-4 w-4 text-slate-400" />
          <h2 className="text-sm font-semibold text-navy-900">Recent Investigations</h2>
          {data && data.length > 0 && <span className="text-xs text-slate-400">{data.length}</span>}
        </div>
        {isFetching && !isLoading && <span className="text-xs text-slate-400">Updating…</span>}
      </div>

      {isLoading && (
        <div className="space-y-2 p-5">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-9 animate-pulse rounded bg-sage-100" />
          ))}
        </div>
      )}
      {isError && <div className="p-5"><ErrorAlert error={toApiError(error)} compact /></div>}
      {data && data.length === 0 && (
        <p className="px-5 py-10 text-center text-sm text-slate-500">No investigations yet. Results appear here after your first run.</p>
      )}

      {data && data.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-sage-50 text-xs text-slate-500">
              <tr>
                <th className="px-5 py-2 font-medium">Time</th>
                <th className="px-3 py-2 font-medium">Cluster</th>
                <th className="px-3 py-2 font-medium">Namespace</th>
                <th className="px-3 py-2 font-medium">Root cause</th>
                <th className="px-3 py-2 font-medium">Confidence</th>
                <th className="px-3 py-2 font-medium">Duration</th>
                <th className="px-5 py-2 font-medium">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-navy-50">
              {data.map((item) => {
                const clickable = item.status !== "failed";
                const active = item.id === activeId;
                const status = STATUS[item.status];
                return (
                  <tr
                    key={item.id}
                    onClick={() => clickable && onOpen(item)}
                    onKeyDown={(e) => clickable && e.key === "Enter" && onOpen(item)}
                    tabIndex={clickable ? 0 : undefined}
                    className={`transition ${active ? "bg-sage-50" : clickable ? "cursor-pointer hover:bg-sage-50" : ""}`}
                  >
                    <td className="px-5 py-2.5 whitespace-nowrap text-slate-500">{formatTimestamp(item.created_at)}</td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-navy-700">{item.cluster_context}</td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-navy-700">{item.namespace}</td>
                    <td className="max-w-md px-3 py-2.5">
                      <p className={`truncate font-medium ${clickable ? "text-navy-900" : "text-slate-500"}`} title={item.root_cause ?? ""}>
                        {item.root_cause ?? "—"}
                      </p>
                      {item.category && item.category !== "healthy" && (
                        <Badge tone={categoryTone(item.category)} className="mt-0.5">{categoryLabel(item.category)}</Badge>
                      )}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap">
                      {item.confidence != null ? (
                        <span className="flex items-center gap-2">
                          <span className="h-1.5 w-12 rounded-full bg-navy-100">
                            <span className={`block h-1.5 rounded-full ${BAR[confidenceTone(item.confidence)]}`} style={{ width: `${item.confidence}%` }} />
                          </span>
                          <span className="text-xs text-slate-600 tabular-nums">{item.confidence}%</span>
                        </span>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap text-xs text-slate-500 tabular-nums">{formatDuration(item.duration_ms)}</td>
                    <td className="px-5 py-2.5 whitespace-nowrap">
                      <Badge tone={status.tone}>{status.text}</Badge>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
