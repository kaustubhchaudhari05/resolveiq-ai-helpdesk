import { NavLink } from "react-router";

import { useOrganizations } from "../features/organizations/organizationContext.ts";
import { isStaffRole } from "../features/tickets/workspace.ts";

/** Main navigation; shown once an organization is selected. */
export function AppNav() {
  const { current } = useOrganizations();
  if (current === null) return null;

  return (
    <nav className="app-nav" aria-label="Main">
      <NavLink to="/" end>
        Home
      </NavLink>
      <NavLink to="/tickets" end>
        Tickets
      </NavLink>
      <NavLink to="/tickets/new">New ticket</NavLink>
      {isStaffRole(current.role) && <NavLink to="/incidents">Incidents</NavLink>}
      <NavLink to="/knowledge">Knowledge</NavLink>
      <NavLink to="/ask">Ask</NavLink>
    </nav>
  );
}
