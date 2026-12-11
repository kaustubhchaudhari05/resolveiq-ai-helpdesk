import { ApiStatus } from "./ApiStatus.tsx";

export function AppHeader() {
  return (
    <header className="app-header">
      <span className="app-header__title">ResolveIQ</span>
      <ApiStatus />
    </header>
  );
}
