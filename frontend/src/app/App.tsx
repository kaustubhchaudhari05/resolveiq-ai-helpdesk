import type { ReactNode } from "react";
import { BrowserRouter, Link, Route, Routes } from "react-router";

import { AppHeader } from "../components/AppHeader.tsx";
import { AuthProvider } from "../features/auth/AuthProvider.tsx";
import { useAuth } from "../features/auth/authContext.ts";
import type { AuthClient } from "../features/auth/authClient.ts";
import { IncidentCreatePage } from "../features/incidents/IncidentCreatePage.tsx";
import { IncidentDetailPage } from "../features/incidents/IncidentDetailPage.tsx";
import { IncidentListPage } from "../features/incidents/IncidentListPage.tsx";
import { AskPage } from "../features/knowledge/AskPage.tsx";
import { KnowledgeDocumentPage } from "../features/knowledge/KnowledgeDocumentPage.tsx";
import { KnowledgeListPage } from "../features/knowledge/KnowledgeListPage.tsx";
import { CurrentOrganization } from "../features/organizations/CurrentOrganization.tsx";
import { useOrganizations } from "../features/organizations/organizationContext.ts";
import { OrganizationProvider } from "../features/organizations/OrganizationProvider.tsx";
import { RequireOrganization } from "../features/organizations/RequireOrganization.tsx";
import { RealtimeProvider } from "../features/realtime/RealtimeProvider.tsx";
import { TicketCreatePage } from "../features/tickets/TicketCreatePage.tsx";
import { TicketDetailPage } from "../features/tickets/TicketDetailPage.tsx";
import { TicketListPage } from "../features/tickets/TicketListPage.tsx";
import { useWorkspace } from "../features/tickets/workspace.ts";

function HomePage() {
  return (
    <>
      <CurrentOrganization />
      <p className="button-row">
        <Link className="button" to="/tickets">
          View tickets
        </Link>
        <Link className="button button--primary" to="/tickets/new">
          New ticket
        </Link>
        <Link className="button" to="/ask">
          Ask the knowledge base
        </Link>
      </p>
    </>
  );
}

/** Incident pages are for staff (incident:read); the API enforces it too. */
function StaffOnly({ children }: { children: ReactNode }) {
  const { isStaff } = useWorkspace();
  if (isStaff) return children;
  return (
    <section aria-labelledby="staff-only-title">
      <h2 id="staff-only-title">Not available</h2>
      <p>Incidents are managed by the support team.</p>
      <p>
        <Link to="/tickets">Go to your tickets</Link>
      </p>
    </section>
  );
}

function PageNotFound() {
  return (
    <section aria-labelledby="page-not-found-title">
      <h2 id="page-not-found-title">Page not found</h2>
      <p>
        <Link to="/">Go to the start page</Link>
      </p>
    </section>
  );
}

function AppRoutes() {
  const { state, signIn } = useAuth();

  switch (state.status) {
    case "loading":
      return <p role="status">Checking sign-in…</p>;
    case "signedOut":
    case "error":
      return (
        <>
          <p>Sign in to see your organization&apos;s helpdesk.</p>
          <button type="button" className="button" onClick={signIn}>
            Sign in
          </button>
        </>
      );
    case "signedIn":
      return (
        <RequireOrganization>
          {(organizationId) => (
            // A new key per organization: no page keeps another organization's state.
            <Routes key={organizationId}>
              <Route path="/" element={<HomePage />} />
              <Route path="/tickets" element={<TicketListPage />} />
              <Route path="/tickets/new" element={<TicketCreatePage />} />
              <Route path="/tickets/:number" element={<TicketDetailPage />} />
              <Route
                path="/incidents"
                element={
                  <StaffOnly>
                    <IncidentListPage />
                  </StaffOnly>
                }
              />
              <Route
                path="/incidents/new"
                element={
                  <StaffOnly>
                    <IncidentCreatePage />
                  </StaffOnly>
                }
              />
              <Route
                path="/incidents/:number"
                element={
                  <StaffOnly>
                    <IncidentDetailPage />
                  </StaffOnly>
                }
              />
              <Route path="/knowledge" element={<KnowledgeListPage />} />
              <Route path="/knowledge/:documentId" element={<KnowledgeDocumentPage />} />
              <Route path="/ask" element={<AskPage />} />
              <Route path="*" element={<PageNotFound />} />
            </Routes>
          )}
        </RequireOrganization>
      );
  }
}

/** One realtime socket for the selected organization (header bell and pages). */
function WorkspaceRealtime({ children }: { children: ReactNode }) {
  const { current } = useOrganizations();
  if (current === null) return children;
  return (
    <RealtimeProvider key={current.organizationId} organizationId={current.organizationId}>
      {children}
    </RealtimeProvider>
  );
}

export function App({ authClient }: { authClient: AuthClient }) {
  return (
    <BrowserRouter>
      <AuthProvider client={authClient}>
        <OrganizationProvider>
          <WorkspaceRealtime>
            <a className="skip-link" href="#main">
              Skip to content
            </a>
            <AppHeader />
            <main id="main" className="app-main" tabIndex={-1}>
              <h1>IT helpdesk</h1>
              <AppRoutes />
            </main>
          </WorkspaceRealtime>
        </OrganizationProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}
