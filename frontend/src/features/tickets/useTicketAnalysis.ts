import { useApiQuery, type ApiQuery } from "../../hooks/useApiQuery.ts";
import { usePollWhile } from "../../hooks/usePollWhile.ts";
import { getTicketAnalysis } from "../../services/aiService.ts";
import type { TicketAnalysis } from "../../types/ai.ts";
import { useRealtimeEvent } from "../realtime/realtimeContext.ts";

export function isActive(analysis: TicketAnalysis | null): boolean {
  return analysis !== null && (analysis.status === "PENDING" || analysis.status === "RUNNING");
}

/**
 * The ticket's newest AI analysis (null = none yet). Reloaded on realtime
 * events; while the socket is down and the analysis is PENDING or RUNNING it is
 * polled instead (until it finishes, a reload fails, or the component unmounts).
 */
export function useTicketAnalysis(
  organizationId: string,
  number: number,
): ApiQuery<TicketAnalysis | null> {
  const query = useApiQuery(`${organizationId}/tickets/${String(number)}/ai-analysis`, (signal) =>
    getTicketAnalysis(organizationId, number, signal),
  );
  useRealtimeEvent(["ai_analysis.changed"], (event) => {
    if (event.type === "resync" || event.ticketNumber === number) query.reload();
  });
  const { state } = query;
  const activeId =
    state.status === "loaded" && state.data !== null && isActive(state.data) ? state.data.id : null;
  usePollWhile(query, activeId);
  return query;
}
