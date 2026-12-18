import type { ReactNode } from "react";

import { useOrganizations } from "./organizationContext.ts";

/**
 * Renders `children(organizationId)` once /me has loaded and an organization
 * is selected; otherwise explains what is missing.
 */
export function RequireOrganization({
  children,
}: {
  children: (organizationId: string) => ReactNode;
}) {
  const { meState, current, reload } = useOrganizations();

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
  return children(current.organizationId);
}
