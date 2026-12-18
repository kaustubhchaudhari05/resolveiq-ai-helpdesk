import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { vi } from "vitest";

import {
  OrganizationContext,
  type OrganizationContextValue,
} from "../features/organizations/organizationContext.ts";
import { TicketCreatePage } from "../features/tickets/TicketCreatePage.tsx";
import { TicketDetailPage } from "../features/tickets/TicketDetailPage.tsx";
import { TicketListPage } from "../features/tickets/TicketListPage.tsx";
import type { OrgRole } from "../types/me.ts";
import { EMMA_ID, ME_ID, ORG_ID } from "./ticketFixtures.ts";

/** Shows the router's current URL so tests can check navigation. */
function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname + location.search}</output>;
}

/**
 * Renders the ticket pages at `path` for a signed-in user with `role` in one
 * organization. EMPLOYEE users are Emma (the fixtures' requester); staff are Alice.
 */
export function renderTicketRoutes(path: string, role: OrgRole = "SUPPORT_AGENT") {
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
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/tickets" element={<TicketListPage />} />
          <Route path="/tickets/new" element={<TicketCreatePage />} />
          <Route path="/tickets/:number" element={<TicketDetailPage />} />
        </Routes>
        <LocationProbe />
      </MemoryRouter>
    </OrganizationContext>,
  );
}
