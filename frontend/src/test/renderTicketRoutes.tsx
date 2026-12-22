import { Route } from "react-router";

import { TicketCreatePage } from "../features/tickets/TicketCreatePage.tsx";
import { TicketDetailPage } from "../features/tickets/TicketDetailPage.tsx";
import { TicketListPage } from "../features/tickets/TicketListPage.tsx";
import type { RealtimeContextValue } from "../features/realtime/realtimeContext.ts";
import type { OrgRole } from "../types/me.ts";
import { renderInWorkspace } from "./renderWorkspace.tsx";

/** Renders the ticket pages at `path` (see renderInWorkspace for the user). */
export function renderTicketRoutes(
  path: string,
  role: OrgRole = "SUPPORT_AGENT",
  realtime: RealtimeContextValue | null = null,
) {
  return renderInWorkspace(
    path,
    role,
    <>
      <Route path="/tickets" element={<TicketListPage />} />
      <Route path="/tickets/new" element={<TicketCreatePage />} />
      <Route path="/tickets/:number" element={<TicketDetailPage />} />
    </>,
    realtime,
  );
}
