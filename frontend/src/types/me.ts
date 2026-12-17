export type OrgRole = "ORG_ADMIN" | "SUPPORT_AGENT" | "EMPLOYEE";

export const ORG_ROLES: readonly OrgRole[] = ["ORG_ADMIN", "SUPPORT_AGENT", "EMPLOYEE"];

export interface Membership {
  organizationId: string;
  organizationName: string;
  organizationSlug: string;
  role: OrgRole;
}

/** GET /api/v1/me */
export interface Me {
  id: string;
  username: string | null;
  email: string | null;
  isSuperAdmin: boolean;
  memberships: Membership[];
}

/** GET /api/v1/organization */
export interface Organization {
  id: string;
  name: string;
  slug: string;
  createdAt: string;
  updatedAt: string;
}
