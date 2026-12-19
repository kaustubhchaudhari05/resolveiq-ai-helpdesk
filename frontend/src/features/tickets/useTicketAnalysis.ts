import { useEffect, useRef } from "react";

import { useApiQuery, type ApiQuery } from "../../hooks/useApiQuery.ts";
import { getTicketAnalysis } from "../../services/aiService.ts";
import type { TicketAnalysis } from "../../types/ai.ts";

export const FAST_POLL_MS = 3_000;
export const SLOW_POLL_MS = 10_000;
/** Poll fast for this long after an analysis starts, then slower. */
export const FAST_POLL_FOR_MS = 60_000;

export function pollDelay(elapsedMs: number): number {
  return elapsedMs < FAST_POLL_FOR_MS ? FAST_POLL_MS : SLOW_POLL_MS;
}

export function isActive(analysis: TicketAnalysis | null): boolean {
  return analysis !== null && (analysis.status === "PENDING" || analysis.status === "RUNNING");
}

/**
 * The ticket's newest AI analysis (null = none yet). While it is PENDING or
 * RUNNING it is reloaded every few seconds; polling stops when it finishes, when
 * a reload fails, or when the component unmounts.
 */
export function useTicketAnalysis(
  organizationId: string,
  number: number,
): ApiQuery<TicketAnalysis | null> {
  const query = useApiQuery(`${organizationId}/tickets/${String(number)}/ai-analysis`, (signal) =>
    getTicketAnalysis(organizationId, number, signal),
  );
  const { state, refreshing, reload } = query;
  const activeId =
    state.status === "loaded" && state.data !== null && isActive(state.data) ? state.data.id : null;
  const since = useRef<{ id: string; at: number } | null>(null);

  useEffect(() => {
    if (activeId === null || refreshing) return;
    if (since.current?.id !== activeId) since.current = { id: activeId, at: Date.now() };
    const timer = setTimeout(reload, pollDelay(Date.now() - since.current.at));
    return () => {
      clearTimeout(timer);
    };
  }, [activeId, refreshing, state, reload]);

  return query;
}
