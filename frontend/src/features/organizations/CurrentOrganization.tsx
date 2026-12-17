import { useEffect, useState } from "react";

import { getCurrentOrganization } from "../../services/meService.ts";
import type { Organization, OrgRole } from "../../types/me.ts";
import { useOrganizations } from "./organizationContext.ts";

const ROLE_LABELS: Record<OrgRole, string> = {
  ORG_ADMIN: "Organization admin",
  SUPPORT_AGENT: "Support agent",
  EMPLOYEE: "Employee",
};

type OrganizationResult =
  | { status: "loaded"; organization: Organization }
  | { status: "error"; message: string };

type OrganizationState = { status: "loading" } | OrganizationResult;

/** The selected organization, fetched with X-Organization-Id, and the user's role in it. */
export function CurrentOrganization() {
  const { meState, current, reload } = useOrganizations();
  const organizationId = current?.organizationId ?? null;
  // The result remembers which organization it belongs to: after switching, the
  // old result no longer matches and the panel shows "loading" until the new one.
  const [result, setResult] = useState<{ id: string; value: OrganizationResult } | null>(null);
  const state: OrganizationState =
    result !== null && result.id === organizationId ? result.value : { status: "loading" };

  useEffect(() => {
    if (organizationId === null) return;
    const controller = new AbortController();
    getCurrentOrganization(organizationId, controller.signal).then(
      (organization) => {
        setResult({ id: organizationId, value: { status: "loaded", organization } });
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        const message = error instanceof Error ? error.message : "Unknown error";
        setResult({ id: organizationId, value: { status: "error", message } });
      },
    );
    return () => {
      controller.abort();
    };
  }, [organizationId]);

  if (meState.status === "idle" || meState.status === "loading") {
    return <p role="status">Loading your organizations…</p>;
  }
  if (meState.status === "error") {
    return (
      <div className="notice notice--error" role="alert">
        <p>Your profile could not be loaded: {meState.message}</p>
        <button type="button" className="button" onClick={reload}>
          Retry
        </button>
      </div>
    );
  }
  if (current === null) {
    return (
      <p>
        You are not a member of any organization yet. Ask an organization admin to add{" "}
        {meState.me.email ? <strong>{meState.me.email}</strong> : "you"}.
      </p>
    );
  }

  return (
    <section className="org-card" aria-labelledby="org-card-title">
      <h2 id="org-card-title">
        {state.status === "loaded" ? state.organization.name : current.organizationName}
      </h2>
      <p>
        Your role: <strong>{ROLE_LABELS[current.role]}</strong>
      </p>
      {state.status === "loading" && <p role="status">Loading organization…</p>}
      {state.status === "error" && (
        <p className="notice notice--error" role="alert">
          The organization could not be loaded: {state.message}
        </p>
      )}
      {state.status === "loaded" && (
        <p className="org-card__meta">
          Slug: <code>{state.organization.slug}</code>
        </p>
      )}
    </section>
  );
}
