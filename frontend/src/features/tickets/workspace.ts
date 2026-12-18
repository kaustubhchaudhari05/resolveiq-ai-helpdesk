import type { OrgRole } from "../../types/me.ts";
import { useOrganizations } from "../organizations/organizationContext.ts";

/**
 * Roles that may manage tickets (ticket:manage, ticket:read_all, comment:internal).
 * Used only to show or hide controls: the backend enforces every permission.
 */
const STAFF_ROLES: readonly OrgRole[] = ["ORG_ADMIN", "SUPPORT_AGENT"];

export function isStaffRole(role: OrgRole): boolean {
  return STAFF_ROLES.includes(role);
}

export interface Workspace {
  organizationId: string;
  userId: string;
  role: OrgRole;
  isStaff: boolean;
}

/** The selected organization and the user's role in it. Use under <RequireOrganization>. */
export function useWorkspace(): Workspace {
  const { meState, current } = useOrganizations();
  if (meState.status !== "loaded" || current === null) {
    throw new Error("useWorkspace must be used inside <RequireOrganization>");
  }
  return {
    organizationId: current.organizationId,
    userId: meState.me.id,
    role: current.role,
    isStaff: isStaffRole(current.role),
  };
}
