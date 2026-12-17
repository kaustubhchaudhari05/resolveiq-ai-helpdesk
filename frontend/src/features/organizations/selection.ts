import type { Membership } from "../../types/me.ts";

/** Remembers the chosen organization id (not a secret: the backend checks membership). */
export const SELECTED_ORGANIZATION_KEY = "resolveiq.selectedOrganizationId";

export function readStoredOrganizationId(): string | null {
  try {
    return window.localStorage.getItem(SELECTED_ORGANIZATION_KEY);
  } catch {
    return null; // storage disabled
  }
}

export function storeOrganizationId(organizationId: string): void {
  try {
    window.localStorage.setItem(SELECTED_ORGANIZATION_KEY, organizationId);
  } catch {
    // storage disabled: the choice is simply not remembered
  }
}

/** The stored organization if the user is still a member of it, otherwise the first one. */
export function pickOrganization(
  memberships: readonly Membership[],
  storedId: string | null,
): string | null {
  const stored = memberships.find((m) => m.organizationId === storedId);
  return (stored ?? memberships[0])?.organizationId ?? null;
}
