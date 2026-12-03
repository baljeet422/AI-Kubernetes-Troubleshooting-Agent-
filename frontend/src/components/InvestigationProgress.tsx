"use client";

import { useEffect, useState } from "react";

import { Card, Icon, Spinner, type IconName } from "@/components/ui";
import { formatDuration } from "@/lib/format";
import type { InvestigationStep } from "@/types";

const STEP_ICONS: Record<string, IconName> = {
  pods: "pods",
  logs: "logs",
  events: "events",
  deployments: "deployments",
  network: "network",
  ai: "ai",
  root_cause: "target",
};

function StatusMarker({ status }: { status: InvestigationStep["status"] }) {
  switch (status) {
    case "done":
      return (
        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-sage-500 text-white">
          <Icon name="check" className="h-3.5 w-3.5" />
        </span>
      );
    case "running":
      return (
        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-sage-50 text-navy-600 ring-2 ring-navy-500">
          <Spinner className="h-3.5 w-3.5" />
        </span>
      );
    case "failed":
      return (
        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-red-500 text-white">
          <Icon name="x" className="h-3.5 w-3.5" />
        </span>
      );
    case "skipped":
      return <span className="flex h-6 w-6 items-center justify-center rounded-full bg-sage-100 text-xs text-slate-400">–</span>;
    default:
      return <span className="h-6 w-6 rounded-full border-2 border-dashed border-navy-100" />;
  }
}

/** Ticking timer while running; the backend's measured duration once finished. */
function Elapsed({ startedAt, running, finalMs }: { startedAt: number | null; running: boolean; finalMs: number | null }) {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (!running || !startedAt) return;
    const id = setInterval(() => setElapsed(Date.now() - startedAt), 200);
    return () => clearInterval(id);
  }, [running, startedAt]);

  const value = running ? elapsed : finalMs;
  if (value == null) return null;
  return (
    <span className="inline-flex items-center gap-1 font-mono text-xs text-slate-500 tabular-nums">
      <Icon name="clock" className="h-3.5 w-3.5" />
      {formatDuration(value)}
    </span>
  );
}

interface Props {
  steps: InvestigationStep[];
  running: boolean;
  liveSource: "realtime" | "polling" | null;
  target: { context: string; namespace: string | null } | null;
  startedAt: number | null;
  durationMs: number | null;
}

export function InvestigationProgress({ steps, running, liveSource, target, startedAt, durationMs }: Props) {
  const [expanded, setExpanded] = useState<boolean | null>(null);
  const isOpen = expanded ?? running; // auto: open while running, collapsed afterwards
  const finished = steps.filter((s) => s.status === "done" || s.status === "skipped").length;
  const failed = steps.find((s) => s.status === "failed");
  const percent = Math.round((finished / steps.length) * 100);
  const scope = target ? `${target.context} · ${target.namespace && target.namespace !== "all" ? target.namespace : "all namespaces"}` : "";

  const title = running ? "Investigating Kubernetes Cluster..." : failed ? "Investigation failed" : "Investigation complete";

  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
        <div className="flex min-w-0 items-center gap-3">
          <span
            className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${
              running ? "bg-sage-50 text-navy-600" : failed ? "bg-red-50 text-red-600" : "bg-sage-50 text-sage-600"
            }`}
          >
            {running ? <Spinner className="h-4 w-4" /> : <Icon name={failed ? "x" : "check"} className="h-5 w-5" />}
          </span>
          <div className="min-w-0">
            <h3 className="font-semibold text-navy-900">{title}</h3>
            <p className="truncate text-xs text-slate-500">
              {scope}
              {running && liveSource && (
                <span className="ml-2 text-slate-400">· live via {liveSource === "realtime" ? "InsForge realtime" : "polling"}</span>
              )}
              {!running && !failed && <span className="ml-2 text-slate-400">· {finished}/{steps.length} steps</span>}
              {failed && <span className="ml-2 text-red-600">· stopped at {failed.label}</span>}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <Elapsed startedAt={startedAt} running={running} finalMs={durationMs} />
          {!running && (
            <button
              type="button"
              onClick={() => setExpanded(!isOpen)}
              className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-slate-600 hover:bg-sage-100"
              aria-expanded={isOpen}
            >
              {isOpen ? "Hide steps" : "Show steps"}
              <Icon name="chevron" className={`h-3.5 w-3.5 transition ${isOpen ? "rotate-180" : ""}`} />
            </button>
          )}
        </div>
      </div>

      <div className="h-1 bg-sage-100">
        <div
          className={`h-1 transition-all duration-500 ${failed ? "bg-red-500" : running ? "bg-navy-500" : "bg-sage-500"}`}
          style={{ width: `${failed ? 100 : percent}%` }}
        />
      </div>

      {isOpen && (
        <ol className="grid gap-x-6 gap-y-3 px-5 py-4 sm:grid-cols-2">
          {steps.map((s) => (
            <li key={s.step} className="flex items-start gap-3">
              <StatusMarker status={s.status} />
              <div className="min-w-0 pt-0.5">
                <p className={`flex items-center gap-1.5 text-sm font-medium ${s.status === "pending" ? "text-slate-400" : "text-navy-800"}`}>
                  <Icon name={STEP_ICONS[s.step] ?? "check"} className="h-3.5 w-3.5 text-slate-400" />
                  {s.label}
                </p>
                {s.message && <p className="truncate text-xs text-slate-500" title={s.message}>{s.message}</p>}
              </div>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}
