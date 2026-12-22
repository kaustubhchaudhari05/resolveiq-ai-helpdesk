import {
  useCallback,
  useEffect,
  useEffectEvent,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { getAccessToken } from "../../lib/api/client.ts";
import { useAuth } from "../auth/authContext.ts";
import { useOrganizations } from "../organizations/organizationContext.ts";
import {
  RealtimeConnection,
  type RealtimeOptions,
  type RealtimeStatus,
} from "./realtimeConnection.ts";
import {
  RealtimeContext,
  type RealtimeContextValue,
  type RealtimeListener,
} from "./realtimeContext.ts";

export type CreateConnection = (options: RealtimeOptions) => RealtimeConnection;

const defaultCreate: CreateConnection = (options) => new RealtimeConnection(options);

/**
 * Keeps one realtime socket open for the selected organization and hands its
 * events to subscribed pages. A membership change reloads /me (role or access
 * may have changed).
 */
export function RealtimeProvider({
  organizationId,
  children,
  createConnection = defaultCreate,
}: {
  organizationId: string;
  children: ReactNode;
  createConnection?: CreateConnection;
}) {
  const { state: authState } = useAuth();
  const { reload: reloadMemberships } = useOrganizations();
  const [status, setStatus] = useState<RealtimeStatus>("connecting");
  const listeners = useRef(new Set<RealtimeListener>());
  const connection = useRef<RealtimeConnection | null>(null);
  const onMembershipChanged = useEffectEvent(reloadMemberships);

  useEffect(() => {
    const current = createConnection({
      organizationId,
      getToken: getAccessToken,
      onStatus: setStatus,
      onForbidden: () => {
        onMembershipChanged();
      },
      onEvent: (event) => {
        if (event.type === "membership.changed") onMembershipChanged();
        for (const listener of listeners.current) listener(event);
      },
    });
    connection.current = current;
    current.start();
    return () => {
      current.stop();
      connection.current = null;
    };
  }, [organizationId, createConnection]);

  // A new auth state object follows every token refresh: send the new token.
  useEffect(() => {
    connection.current?.reauthenticate();
  }, [authState]);

  const subscribe = useCallback((listener: RealtimeListener) => {
    listeners.current.add(listener);
    return () => {
      listeners.current.delete(listener);
    };
  }, []);

  const value = useMemo<RealtimeContextValue>(() => ({ status, subscribe }), [status, subscribe]);
  return <RealtimeContext value={value}>{children}</RealtimeContext>;
}
