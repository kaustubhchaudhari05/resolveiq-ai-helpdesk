import { useOrganizations } from "./organizationContext.ts";

/** Header dropdown of the user's organizations. Hidden until /me has loaded. */
export function OrganizationSwitcher() {
  const { meState, current, select } = useOrganizations();
  if (meState.status !== "loaded" || current === null) return null;

  return (
    <label className="org-switcher">
      <span>Organization</span>
      <select
        value={current.organizationId}
        onChange={(event) => {
          select(event.target.value);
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
