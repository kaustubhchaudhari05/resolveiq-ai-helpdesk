import { AuthControls } from "../features/auth/AuthControls.tsx";
import { NotificationBell } from "../features/notifications/NotificationBell.tsx";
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
        <NotificationBell />
        <ApiStatus />
        <AuthControls />
      </span>
    </header>
  );
}
