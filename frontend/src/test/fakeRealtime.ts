import type { RealtimeStatus } from "../features/realtime/realtimeConnection.ts";
import type {
  RealtimeContextValue,
  RealtimeListener,
} from "../features/realtime/realtimeContext.ts";
import type { RealtimeEvent } from "../features/realtime/realtimeEvents.ts";

/** A realtime context for page tests: `emit` delivers an event to subscribers. */
export function fakeRealtime(status: RealtimeStatus = "live") {
  const listeners = new Set<RealtimeListener>();
  const value: RealtimeContextValue = {
    status,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
  return {
    value,
    emit: (event: RealtimeEvent) => {
      for (const listener of listeners) listener(event);
    },
    listenerCount: () => listeners.size,
  };
}
