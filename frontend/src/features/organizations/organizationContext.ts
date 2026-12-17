import { createContext, useContext } from "react";

import type { Me, Membership } from "../../types/me.ts";

export type MeResult = { status: "loaded"; me: Me } | { status: "error"; message: string };

export type MeState = { status: "idle" } | { status: "loading" } | MeResult;

export interface OrganizationContextValue {
  meState: MeState;
  /** The selected membership, or null when signed out or without memberships. */
  current: Membership | null;
  select: (organizationId: string) => void;
  reload: () => void;
}

export const OrganizationContext = createContext<OrganizationContextValue | null>(null);

export function useOrganizations(): OrganizationContextValue {
  const value = useContext(OrganizationContext);
  if (!value) throw new Error("useOrganizations must be used inside <OrganizationProvider>");
  return value;
}
