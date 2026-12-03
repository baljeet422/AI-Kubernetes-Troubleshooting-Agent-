"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef, useState } from "react";

import { fetchProgress, runInvestigation, toApiError } from "@/services/api";
import { pollProgress, subscribeToProgress, type ProgressEvent } from "@/services/realtime";
import type { ApiError, InvestigateResponse, InvestigationStep } from "@/types";

export const INITIAL_STEPS: InvestigationStep[] = [
  { step: "pods", label: "Checking Pods", status: "pending", message: "" },
  { step: "logs", label: "Reading Logs", status: "pending", message: "" },
  { step: "events", label: "Analyzing Events", status: "pending", message: "" },
  { step: "deployments", label: "Inspecting Deployments", status: "pending", message: "" },
  { step: "network", label: "Checking Networking", status: "pending", message: "" },
  { step: "ai", label: "AI Reasoning", status: "pending", message: "" },
  { step: "root_cause", label: "Root Cause Found", status: "pending", message: "" },
];

export type InvestigationState = "idle" | "running" | "success" | "error";

function newId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  // Fallback for non-secure contexts (plain http on a LAN IP)
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
  });
}

export function useInvestigation() {
  const queryClient = useQueryClient();
  const [state, setState] = useState<InvestigationState>("idle");
  const [steps, setSteps] = useState<InvestigationStep[]>(INITIAL_STEPS);
  const [result, setResult] = useState<InvestigateResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [target, setTarget] = useState<{ context: string; namespace: string | null } | null>(null);
  const [liveSource, setLiveSource] = useState<"realtime" | "polling" | null>(null);
  const [run, setRun] = useState<{ id: string; startedAt: number } | null>(null);
  const running = useRef(false);

  const applyEvent = useCallback((event: ProgressEvent) => {
    setSteps((prev) =>
      prev.map((s) =>
        s.step === event.step ? { ...s, status: event.status, message: event.message ?? s.message } : s,
      ),
    );
  }, []);

  const investigate = useCallback(
    async (context: string, namespace: string | null) => {
      if (running.current) return;
      running.current = true;
      const investigationId = newId();
      setRun({ id: investigationId, startedAt: Date.now() });
      setTarget({ context, namespace });
      setState("running");
      setResult(null);
      setError(null);
      setSteps(INITIAL_STEPS.map((s) => ({ ...s })));

      // Live progress: InsForge realtime first, polling as fallback
      let stop: (() => void) | null = await subscribeToProgress(investigationId, applyEvent);
      if (stop) {
        setLiveSource("realtime");
      } else {
        setLiveSource("polling");
        stop = pollProgress(investigationId, setSteps);
      }

      try {
        const data = await runInvestigation({ context, namespace, investigation_id: investigationId });
        setSteps(data.steps);
        setResult(data);
        setState("success");
      } catch (err) {
        setError(toApiError(err));
        setState("error");
        try {
          // Show which step failed (the backend marks it before returning the error)
          setSteps((await fetchProgress(investigationId)).steps);
        } catch {
          setSteps((prev) => {
            const firstOpen = prev.findIndex((s) => s.status === "running" || s.status === "pending");
            return prev.map((s, i) =>
              i === firstOpen ? { ...s, status: "failed" } : i > firstOpen && firstOpen >= 0 ? { ...s, status: "skipped" } : s,
            );
          });
        }
      } finally {
        stop?.();
        running.current = false;
        queryClient.invalidateQueries({ queryKey: ["history"] });
      }
    },
    [applyEvent, queryClient],
  );

  /** Show a diagnosis from history without running a new investigation. */
  const showFromHistory = useCallback((data: InvestigateResponse) => {
    if (running.current) return;
    setResult(data);
    setError(null);
    setState("success");
    setRun(null);
    setSteps(INITIAL_STEPS.map((s) => ({ ...s, status: "done" })));
    setTarget({ context: data.context, namespace: data.namespace });
  }, []);

  return { state, steps, result, error, target, liveSource, run, investigate, showFromHistory };
}
