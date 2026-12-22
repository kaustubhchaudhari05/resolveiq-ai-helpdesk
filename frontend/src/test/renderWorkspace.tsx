import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, Routes, useLocation } from "react-router";
import { vi } from "vitest";

import {
  OrganizationContext,
  type OrganizationContextValue,
} from "../features/organizations/organizationContext.ts";
import {
  RealtimeContext,
  type RealtimeContextValue,
} from "../features/realtime/realtimeContext.ts";
import type { OrgRole } from "../types/me.ts";
import { EMMA_ID, ME_ID, ORG_ID } from "./ticketFixtures.ts";

/** Shows the router's current URL so tests can check navigation. */
function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname + location.search}</output>;
}

/**
 * Renders `routes` at `path` for a signed-in user with `role` in one
 * organization. EMPLOYEE users are Emma (the fixtures' requester); staff are Alice.
 * Without `realtime` there is no socket (pages poll, as when disconnected).
 */
export function renderInWorkspace(
  path: string,
  role: OrgRole,
  routes: ReactNode,
  realtime: RealtimeContextValue | null = null,
) {
  const userId = role === "EMPLOYEE" ? EMMA_ID : ME_ID;
  const membership = {
    organizationId: ORG_ID,
    organizationName: "Acme",
    organizationSlug: "acme",
    role,
  };
  const value: OrganizationContextValue = {
    meState: {
      status: "loaded",
      me: {
        id: userId,
        username: "user",
        email: null,
        isSuperAdmin: false,
        memberships: [membership],
      },
    },
    current: membership,
    select: vi.fn(),
    reload: vi.fn(),
  };
  return render(
    <OrganizationContext value={value}>
      <RealtimeContext value={realtime}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>{routes}</Routes>
          <LocationProbe />
        </MemoryRouter>
      </RealtimeContext>
    </OrganizationContext>,
  );
}
