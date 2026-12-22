import { Route } from "react-router";

import { IncidentCreatePage } from "../features/incidents/IncidentCreatePage.tsx";
import { IncidentDetailPage } from "../features/incidents/IncidentDetailPage.tsx";
import { IncidentListPage } from "../features/incidents/IncidentListPage.tsx";
import type { RealtimeContextValue } from "../features/realtime/realtimeContext.ts";
import type { OrgRole } from "../types/me.ts";
import { renderInWorkspace } from "./renderWorkspace.tsx";

/** Renders the incident pages at `path` (see renderInWorkspace for the user). */
export function renderIncidentRoutes(
  path: string,
  role: OrgRole = "SUPPORT_AGENT",
  realtime: RealtimeContextValue | null = null,
) {
  return renderInWorkspace(
    path,
    role,
    <>
      <Route path="/incidents" element={<IncidentListPage />} />
      <Route path="/incidents/new" element={<IncidentCreatePage />} />
      <Route path="/incidents/:number" element={<IncidentDetailPage />} />
      <Route path="/tickets/:number" element={<p>Ticket page</p>} />
    </>,
    realtime,
  );
}
