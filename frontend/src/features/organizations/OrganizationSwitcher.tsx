import { useLocation, useNavigate } from "react-router";

import { useOrganizations } from "./organizationContext.ts";

/** Header dropdown of the user's organizations. Hidden until /me has loaded. */
export function OrganizationSwitcher() {
  const { meState, current, select } = useOrganizations();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  if (meState.status !== "loaded" || current === null) return null;

  return (
    <label className="org-switcher">
      <span>Organization</span>
      <select
        value={current.organizationId}
        onChange={(event) => {
          select(event.target.value);
          // Ticket numbers and filters belong to the previous organization.
          if (pathname.startsWith("/tickets")) void navigate("/tickets");
        }}
      >
        {meState.me.memberships.map((m) => (
          <option key={m.organizationId} value={m.organizationId}>
            {m.organizationName}
          </option>
        ))}
      </select>
    </label>
  );
}
