"use client";

import { useState } from "react";

import { EvidenceSummary } from "@/components/EvidenceSummary";
import { Badge, Card, CopyButton, Icon } from "@/components/ui";
import { categoryTone, confidenceTone, formatDuration, sourceLabel } from "@/lib/format";
import type { Diagnosis, EvidencePayload } from "@/types";

type Tab = "fix" | "evidence" | "findings" | "raw";

interface Props {
  diagnosis: Diagnosis;
  context: string;
  namespace: string;
  evidence: EvidencePayload;
  durationMs: number | null;
}

const BAR_COLOR = { green: "bg-sage-500", amber: "bg-amber-500", red: "bg-red-500" } as const;

export function DiagnosisCard({ diagnosis, context, namespace, evidence, durationMs }: Props) {
  const scope = namespace === "all" ? "all namespaces" : `namespace ${namespace}`;
  if (!diagnosis.issue_detected) {
    return <HealthyCard diagnosis={diagnosis} context={context} scope={scope} evidence={evidence} />;
  }
  return <IssueCard diagnosis={diagnosis} context={context} scope={scope} evidence={evidence} durationMs={durationMs} />;
}

/* ------------------------------------------------------------------ */

function HealthyCard({ diagnosis, context, scope, evidence }: { diagnosis: Diagnosis; context: string; scope: string; evidence: EvidencePayload }) {
  return (
    <div className="space-y-4">
      <Card className="overflow-hidden border-sage-200">
        <div className="flex items-start gap-4 bg-linear-to-br from-sage-50 to-white p-6">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-sage-500 text-white shadow-sm">
            <Icon name="shield" className="h-6 w-6" />
          </span>
          <div>
            <p className="text-lg font-semibold text-sage-900">No critical Kubernetes issues detected.</p>
            <p className="text-sm font-medium text-sage-800">Cluster appears healthy.</p>
            <p className="mt-2 text-sm text-sage-800/90">{diagnosis.explanation}</p>
            <p className="mt-2 text-xs text-sage-700/80">{context} · {scope}</p>
            {diagnosis.warnings.map((w) => (
              <p key={w} className="mt-2 text-xs text-amber-800">{w}</p>
            ))}
          </div>
        </div>
      </Card>
      <EvidenceSummary evidence={evidence} />
    </div>
  );
}

/* ------------------------------------------------------------------ */

function IssueCard({ diagnosis, context, scope, evidence, durationMs }: { diagnosis: Diagnosis; context: string; scope: string; evidence: EvidencePayload; durationMs: number | null }) {
  const signals = diagnosis.signals ?? [];
  const findingsCount = signals.length || 1 + diagnosis.secondary_issues.length;
  const hasRaw = !!evidence.pods;
  const [tab, setTab] = useState<Tab>("fix");
  const tone = confidenceTone(diagnosis.confidence);
  const levelText = { high: "High confidence", medium: "Medium confidence", low: "Low confidence" }[diagnosis.confidence_level];

  const tabs: { id: Tab; label: string; show: boolean }[] = [
    { id: "fix", label: "Suggested fix", show: true },
    { id: "evidence", label: "Evidence", show: true },
    { id: "findings", label: `All findings (${findingsCount})`, show: true },
    { id: "raw", label: "Raw data", show: hasRaw },
  ];

  return (
    <div className="space-y-4">
      <Card className="overflow-hidden">
        {/* Hero */}
        <div className="border-l-4 border-red-500 p-4 sm:p-6">
          <div className="flex flex-col gap-5 md:flex-row md:items-start md:justify-between md:gap-6">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={categoryTone(diagnosis.category)}>
                  <Icon name="target" className="h-3 w-3" />
                  {diagnosis.category_label}
                </Badge>
                {diagnosis.source === "ai" ? (
                  <Badge tone="violet">
                    <Icon name="ai" className="h-3 w-3" />
                    AI diagnosis{diagnosis.model ? ` · ${diagnosis.model}` : ""}
                  </Badge>
                ) : (
                  <Badge tone="slate">Rule-based diagnosis</Badge>
                )}
              </div>
              <p className="mt-3 text-xs font-semibold tracking-wide text-slate-500 uppercase">Root cause</p>
              <h3 className="mt-0.5 text-xl font-semibold tracking-tight break-words text-navy-900 sm:text-2xl">{diagnosis.root_cause}</h3>
              <p className="mt-2 max-w-3xl text-sm leading-relaxed text-slate-600">{diagnosis.explanation}</p>
              <p className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                <span className="inline-flex items-center gap-1"><Icon name="server" className="h-3.5 w-3.5" />{context}</span>
                <span>{scope}</span>
                {durationMs != null && durationMs > 0 && (
                  <span className="inline-flex items-center gap-1"><Icon name="clock" className="h-3.5 w-3.5" />{formatDuration(durationMs)}</span>
                )}
              </p>
            </div>

            <div className="w-full shrink-0 rounded-lg bg-sage-50 p-4 md:w-44">
              <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Confidence</p>
              <p className="mt-1 text-3xl font-bold text-navy-900 tabular-nums">{diagnosis.confidence}%</p>
              <div className="mt-2 h-2 rounded-full bg-navy-100">
                <div className={`h-2 rounded-full ${BAR_COLOR[tone as keyof typeof BAR_COLOR]}`} style={{ width: `${diagnosis.confidence}%` }} />
              </div>
              <p className="mt-1.5 text-xs text-slate-500">{levelText}</p>
            </div>
          </div>

          {diagnosis.warnings.length > 0 && (
            <div className="mt-4 flex gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              <Icon name="alert" className="mt-px h-4 w-4 shrink-0 text-amber-600" />
              <div className="space-y-1">
                {diagnosis.warnings.map((w) => (
                  <p key={w}>{w}</p>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Tabs */}
        <div role="tablist" className="flex gap-1 overflow-x-auto border-t border-b border-navy-100 bg-sage-50/60 px-4">
          {tabs.filter((t) => t.show).map((t) => (
            <button
              key={t.id}
              role="tab"
              type="button"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`-mb-px border-b-2 px-3 py-2.5 text-sm font-medium whitespace-nowrap transition ${
                tab === t.id ? "border-sage-600 text-navy-700" : "border-transparent text-slate-500 hover:text-navy-800"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="p-4 sm:p-6">
          {tab === "fix" && <FixTab diagnosis={diagnosis} />}
          {tab === "evidence" && <EvidenceTab diagnosis={diagnosis} />}
          {tab === "findings" && <FindingsTab diagnosis={diagnosis} />}
          {tab === "raw" && <RawTab evidence={evidence} />}
        </div>
      </Card>

      <EvidenceSummary evidence={evidence} />
    </div>
  );
}

/* ---------- Tabs ---------- */

function SectionTitle({ children }: { children: React.ReactNode }) {
  return <h4 className="mb-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">{children}</h4>;
}

function FixTab({ diagnosis }: { diagnosis: Diagnosis }) {
  const commands = diagnosis.kubectl_commands;
  return (
    <div className="space-y-6">
      <div className="flex gap-3 rounded-lg border border-sage-100 bg-sage-50/60 p-4">
        <Icon name="wrench" className="mt-0.5 h-5 w-5 shrink-0 text-navy-600" />
        <div>
          <p className="text-sm font-semibold text-navy-900">Suggested Fix</p>
          <p className="mt-0.5 text-sm text-navy-700">{diagnosis.fix}</p>
        </div>
      </div>

      {commands.length > 0 && (
        <div>
          <SectionTitle>kubectl commands</SectionTitle>
          <div className="overflow-hidden rounded-lg bg-navy-950 ring-1 ring-navy-800">
            <div className="flex items-center justify-between border-b border-navy-800 px-3 py-1.5">
              <span className="inline-flex items-center gap-1.5 text-xs text-slate-400">
                <Icon name="terminal" className="h-3.5 w-3.5" />
                Run in order · review before applying
              </span>
              <CopyButton text={commands.join("\n")} label="Copy all" dark />
            </div>
            <ol className="divide-y divide-navy-800">
              {commands.map((cmd, i) => (
                <li key={cmd} className="group flex items-start gap-3 px-3 py-2">
                  <span className="mt-0.5 w-4 shrink-0 text-right font-mono text-xs text-slate-500 select-none">{i + 1}</span>
                  <code className="min-w-0 flex-1 font-mono text-xs leading-relaxed break-all text-sage-300">
                    <span className="text-slate-500 select-none">$ </span>
                    {cmd}
                  </code>
                  <CopyButton text={cmd} dark />
                </li>
              ))}
            </ol>
          </div>
        </div>
      )}

      {diagnosis.yaml_patch && (
        <div>
          <div className="mb-2 flex items-center justify-between">
            <SectionTitle>YAML change</SectionTitle>
            <CopyButton text={diagnosis.yaml_patch} />
          </div>
          <pre className="overflow-x-auto rounded-lg border border-navy-100 bg-sage-50 p-4 font-mono text-xs leading-relaxed text-navy-800">
            {diagnosis.yaml_patch}
          </pre>
        </div>
      )}

      <div>
        <SectionTitle>Prevention</SectionTitle>
        <p className="text-sm text-navy-700">{diagnosis.prevention}</p>
      </div>
    </div>
  );
}

function EvidenceTab({ diagnosis }: { diagnosis: Diagnosis }) {
  return (
    <div className="grid gap-6 lg:grid-cols-5">
      <div className="lg:col-span-3">
        <SectionTitle>Key evidence</SectionTitle>
        {diagnosis.evidence.length > 0 ? (
          <ul className="space-y-1.5 rounded-lg bg-navy-950 p-3">
            {diagnosis.evidence.map((e) => (
              <li key={e} className="font-mono text-xs leading-relaxed break-words text-navy-100">{e}</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-slate-500">No evidence lines recorded.</p>
        )}
        {diagnosis.affected_resources.length > 0 && (
          <div className="mt-4">
            <SectionTitle>Affected resources</SectionTitle>
            <div className="flex flex-wrap gap-2">
              {diagnosis.affected_resources.map((r) => (
                <span key={`${r.kind}/${r.namespace}/${r.name}`} className="rounded-md border border-navy-100 bg-white px-2 py-1 font-mono text-xs text-navy-700">
                  {r.kind} {r.namespace}/{r.name}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
      <div className="lg:col-span-2">
        <SectionTitle>Why this confidence</SectionTitle>
        <ul className="space-y-2">
          {diagnosis.confidence_reasoning.map((r) => (
            <li key={r} className="flex gap-2 text-sm text-navy-700">
              <Icon name="check" className="mt-0.5 h-4 w-4 shrink-0 text-sage-600" />
              {r}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function FindingsTab({ diagnosis }: { diagnosis: Diagnosis }) {
  const signals = diagnosis.signals ?? [];
  if (signals.length === 0) {
    // Older history entries only stored text summaries
    return (
      <ul className="space-y-2 text-sm text-navy-700">
        <li className="font-medium">{diagnosis.root_cause}</li>
        {diagnosis.secondary_issues.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ul>
    );
  }
  return (
    <ol className="space-y-2">
      {signals.map((s, i) => (
        <li key={`${s.category}-${s.resource.namespace}-${s.resource.name}`} className={`flex flex-wrap items-center gap-3 rounded-lg border p-3 ${i === 0 ? "border-red-200 bg-red-50/50" : "border-navy-100"}`}>
          <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${i === 0 ? "bg-red-500 text-white" : "bg-sage-100 text-slate-600"}`}>
            {i + 1}
          </span>
          <div className="min-w-0 flex-1">
            <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-navy-900">
              {s.label}
              {i === 0 && <Badge tone="red">Primary</Badge>}
            </p>
            <p className="truncate font-mono text-xs text-slate-500">
              {s.resource.kind} {s.resource.namespace}/{s.resource.name}
              {s.pods.length > 0 && ` · ${s.pods.length} pod${s.pods.length === 1 ? "" : "s"}`}
            </p>
          </div>
          <div className="flex flex-wrap gap-1">
            {s.sources.map((src) => (
              <Badge key={src} tone="slate">{sourceLabel(src)}</Badge>
            ))}
          </div>
        </li>
      ))}
    </ol>
  );
}

const RAW_SECTIONS = ["pods", "logs", "events", "deployments", "network"] as const;

function RawTab({ evidence }: { evidence: EvidencePayload }) {
  return (
    <div className="space-y-2">
      <p className="mb-3 text-xs text-slate-500">
        Exactly what the investigation layer collected with kubectl. Env var values are never collected and secrets in logs are masked.
      </p>
      {RAW_SECTIONS.filter((k) => evidence[k] !== undefined).map((key) => {
        const json = JSON.stringify(evidence[key], null, 2);
        return (
          <details key={key} className="group rounded-lg border border-navy-100 open:bg-sage-50/50">
            <summary className="flex cursor-pointer list-none items-center justify-between px-3 py-2 text-sm font-medium text-navy-800 capitalize">
              {key}
              <Icon name="chevron" className="h-4 w-4 text-slate-400 transition group-open:rotate-180" />
            </summary>
            <div className="border-t border-navy-100 p-3">
              <div className="mb-2 flex justify-end">
                <CopyButton text={json} label="Copy JSON" />
              </div>
              <pre className="max-h-96 overflow-auto rounded-md bg-navy-950 p-3 font-mono text-xs text-navy-100">{json}</pre>
            </div>
          </details>
        );
      })}
    </div>
  );
}
