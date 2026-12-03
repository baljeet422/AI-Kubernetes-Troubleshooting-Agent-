import { getInsforge } from "@/services/insforge";
import { fetchProgress } from "@/services/api";
import type { InvestigationStep, StepStatus } from "@/types";

export interface ProgressEvent {
  step: string;
  label?: string;
  status: StepStatus;
  message?: string;
  investigation_id?: string;
}

type Unsubscribe = () => void;

/**
 * Subscribe to live investigation progress through InsForge realtime.
 * The backend inserts rows into `investigation_progress`; a database trigger
 * publishes each row to channel `investigation:<id>` as event `progress`.
 *
 * Returns null when realtime is unavailable, so the caller can fall back to polling.
 */
export async function subscribeToProgress(
  investigationId: string,
  onEvent: (event: ProgressEvent) => void,
): Promise<Unsubscribe | null> {
  const insforge = getInsforge();
  if (!insforge) return null;

  const channel = `investigation:${investigationId}`;
  try {
    await insforge.realtime.connect();
    const response = await insforge.realtime.subscribe(channel);
    if (!response.ok) {
      console.warn("Realtime subscribe failed:", response.error?.message);
      return null;
    }
  } catch (err) {
    console.warn("Realtime unavailable, falling back to polling", err);
    return null;
  }

  const handler = (payload: ProgressEvent & { meta?: { channel?: string } }) => {
    // InsForge reports the room as "realtime:<channel>"; accept both forms.
    const room = payload.meta?.channel?.replace(/^realtime:/, "");
    if (room && room !== channel) return;
    if (payload.investigation_id && payload.investigation_id !== investigationId) return;
    onEvent(payload);
  };
  insforge.realtime.on<ProgressEvent & { meta?: { channel?: string } }>("progress", handler);

  return () => {
    insforge.realtime.off("progress", handler);
    insforge.realtime.unsubscribe(channel);
  };
}

/** Fallback: poll the backend's in-memory progress endpoint. */
export function pollProgress(
  investigationId: string,
  onSteps: (steps: InvestigationStep[]) => void,
  intervalMs = 700,
): Unsubscribe {
  let stopped = false;
  const tick = async () => {
    if (stopped) return;
    try {
      const { steps, done } = await fetchProgress(investigationId);
      if (!stopped) onSteps(steps);
      if (done) return;
    } catch {
      // progress not created yet (404) - keep polling
    }
    if (!stopped) setTimeout(tick, intervalMs);
  };
  setTimeout(tick, 300);
  return () => {
    stopped = true;
  };
}
