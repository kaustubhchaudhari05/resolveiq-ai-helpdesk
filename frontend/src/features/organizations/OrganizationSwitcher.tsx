import { useLocation, useNavigate } from "react-router";

import { useOrganizations } from "./organizationContext.ts";

/**
 * Where to go after switching organization: ticket numbers, filters and
 * document ids belong to the previous organization, so their pages are left
 * for the list. null = stay.
 */
export function pathAfterSwitch(pathname: string): string | null {
  if (pathname.startsWith("/tickets")) return "/tickets";
  if (pathname.startsWith("/knowledge")) return "/knowledge";
  if (pathname.startsWith("/incidents")) return "/incidents";
  return null;
}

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
          const target = pathAfterSwitch(pathname);
          if (target !== null) void navigate(target);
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
