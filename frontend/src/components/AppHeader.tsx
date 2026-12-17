import { AuthControls } from "../features/auth/AuthControls.tsx";
import { OrganizationSwitcher } from "../features/organizations/OrganizationSwitcher.tsx";
import { ApiStatus } from "./ApiStatus.tsx";

export function AppHeader() {
  return (
    <header className="app-header">
      <span className="app-header__title">ResolveIQ</span>
      <OrganizationSwitcher />
      <span className="app-header__end">
        <ApiStatus />
        <AuthControls />
      </span>
    </header>
  );
}
