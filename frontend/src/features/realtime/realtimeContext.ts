import { createContext, useContext, useEffect, useEffectEvent } from "react";

import type { RealtimeStatus } from "./realtimeConnection.ts";
import type { RealtimeEvent, RealtimeEventType } from "./realtimeEvents.ts";

export type RealtimeListener = (event: RealtimeEvent) => void;

export interface RealtimeContextValue {
  status: RealtimeStatus;
  /** Returns the unsubscribe function. */
  subscribe: (listener: RealtimeListener) => () => void;
}

export const RealtimeContext = createContext<RealtimeContextValue | null>(null);

/**
 * True while the socket is connected. Without a provider (e.g. in tests) it is
 * false, so pages keep polling.
 */
export function useRealtimeLive(): boolean {
  return useContext(RealtimeContext)?.status === "live";
}

/**
 * Calls `handler` for realtime events of the given types and for `resync` (after
 * a reconnect, when events may have been missed). Without a provider it does
 * nothing.
 */
export function useRealtimeEvent<K extends Exclude<RealtimeEventType, "resync">>(
  types: readonly K[],
  handler: (event: Extract<RealtimeEvent, { type: K | "resync" }>) => void,
): void {
  const context = useContext(RealtimeContext);
  const onEvent = useEffectEvent(handler);
  const subscribe = context?.subscribe;
  const typeKey = types.join(",");

  useEffect(() => {
    if (subscribe === undefined) return;
    const wanted = new Set(typeKey.split(","));
    return subscribe((event) => {
      if (event.type === "resync" || wanted.has(event.type)) {
        onEvent(event as Extract<RealtimeEvent, { type: K | "resync" }>);
      }
    });
  }, [subscribe, typeKey]);
}
