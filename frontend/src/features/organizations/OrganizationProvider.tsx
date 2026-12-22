import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { getMe } from "../../services/meService.ts";
import { useAuth } from "../auth/authContext.ts";
import {
  OrganizationContext,
  type MeResult,
  type MeState,
  type OrganizationContextValue,
} from "./organizationContext.ts";
import { pickOrganization, readStoredOrganizationId, storeOrganizationId } from "./selection.ts";

/** Loads /me once signed in and tracks which organization the user is working in. */
export function OrganizationProvider({ children }: { children: ReactNode }) {
  const { state: authState } = useAuth();
  const [selectedId, setSelectedId] = useState<string | null>(readStoredOrganizationId);
  const [attempt, setAttempt] = useState(0);
  // A /me result belongs to one user and one attempt: after a sign-out, a different
  // user signing in, or a reload, the old result no longer matches.
  const user = authState.status === "signedIn" ? (authState.username ?? "") : null;
  const requestKey = user === null ? null : `${user}#${String(attempt)}`;
  const [result, setResult] = useState<{ key: string; user: string; value: MeResult } | null>(
    null,
  );

  let meState: MeState;
  if (requestKey === null) meState = { status: "idle" };
  else if (result?.key === requestKey) meState = result.value;
  // A reload for the same user keeps the loaded data visible (no page flash).
  else if (result?.user === user && result.value.status === "loaded") meState = result.value;
  else meState = { status: "loading" };

  useEffect(() => {
    if (requestKey === null || user === null) return;
    const controller = new AbortController();
    getMe(controller.signal).then(
      (me) => {
        setResult({ key: requestKey, user, value: { status: "loaded", me } });
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        const message = error instanceof Error ? error.message : "Unknown error";
        setResult({ key: requestKey, user, value: { status: "error", message } });
      },
    );
    return () => {
      controller.abort();
    };
  }, [requestKey, user]);

  const memberships = meState.status === "loaded" ? meState.me.memberships : [];
  const currentId = pickOrganization(memberships, selectedId);
  const current = memberships.find((m) => m.organizationId === currentId) ?? null;

  const select = useCallback((organizationId: string) => {
    setSelectedId(organizationId);
    storeOrganizationId(organizationId);
  }, []);

  const reload = useCallback(() => {
    setAttempt((value) => value + 1);
  }, []);

  const value = useMemo<OrganizationContextValue>(
    () => ({ meState, current, select, reload }),
    [meState, current, select, reload],
  );
  return <OrganizationContext value={value}>{children}</OrganizationContext>;
}
