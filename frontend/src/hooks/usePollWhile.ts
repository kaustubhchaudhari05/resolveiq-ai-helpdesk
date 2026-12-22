import { useEffect, useRef } from "react";

import { useRealtimeLive } from "../features/realtime/realtimeContext.ts";
import type { ApiQuery } from "./useApiQuery.ts";

export const FAST_POLL_MS = 3_000;
export const SLOW_POLL_MS = 10_000;
/** Poll fast for this long after background work starts, then slower. */
export const FAST_POLL_FOR_MS = 60_000;

export function pollDelay(elapsedMs: number): number {
  return elapsedMs < FAST_POLL_FOR_MS ? FAST_POLL_MS : SLOW_POLL_MS;
}

/**
 * Reloads `query` every few seconds while `activeKey` is not null. The key names
 * the running work (e.g. an analysis id): a new key, or a key after a pause,
 * restarts the fast phase.
 * Polling stops when the key becomes null, when a reload fails (the query is
 * then in its error state, so no key), or when the component unmounts.
 * While the realtime socket is live the page reloads on events instead, so
 * polling pauses (the fallback for a lost connection).
 */
export function usePollWhile<T>(query: ApiQuery<T>, key: string | null): void {
  const { state, refreshing, reload } = query;
  const since = useRef<{ key: string; at: number } | null>(null);
  const activeKey = useRealtimeLive() ? null : key;

  useEffect(() => {
    if (activeKey === null) {
      since.current = null; // the next run starts with fast polling again
      return;
    }
    if (refreshing) return;
    if (since.current?.key !== activeKey) since.current = { key: activeKey, at: Date.now() };
    const timer = setTimeout(reload, pollDelay(Date.now() - since.current.at));
    return () => {
      clearTimeout(timer);
    };
  }, [activeKey, refreshing, state, reload]);
}
