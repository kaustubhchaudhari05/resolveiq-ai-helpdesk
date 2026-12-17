import { AppHeader } from "../components/AppHeader.tsx";
import { AuthProvider } from "../features/auth/AuthProvider.tsx";
import { useAuth } from "../features/auth/authContext.ts";
import type { AuthClient } from "../features/auth/authClient.ts";
import { CurrentOrganization } from "../features/organizations/CurrentOrganization.tsx";
import { OrganizationProvider } from "../features/organizations/OrganizationProvider.tsx";

function Home() {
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
      return <CurrentOrganization />;
  }
}

export function App({ authClient }: { authClient: AuthClient }) {
  return (
    <AuthProvider client={authClient}>
      <OrganizationProvider>
        <a className="skip-link" href="#main">
          Skip to content
        </a>
        <AppHeader />
        <main id="main" className="app-main" tabIndex={-1}>
          <h1>IT helpdesk</h1>
          <Home />
        </main>
      </OrganizationProvider>
    </AuthProvider>
  );
}
