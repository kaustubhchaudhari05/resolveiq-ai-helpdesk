import { AuthControls } from "../features/auth/AuthControls.tsx";
import { OrganizationSwitcher } from "../features/organizations/OrganizationSwitcher.tsx";
import { ApiStatus } from "./ApiStatus.tsx";
import { AppNav } from "./AppNav.tsx";

export function AppHeader() {
  return (
    <header className="app-header">
      <span className="app-header__title">ResolveIQ</span>
      <OrganizationSwitcher />
      <AppNav />
      <span className="app-header__end">
        <ApiStatus />
        <AuthControls />
      </span>
    </header>
  );
}
