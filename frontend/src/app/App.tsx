import { AppHeader } from "../components/AppHeader.tsx";

export function App() {
  return (
    <>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <AppHeader />
      <main id="main" className="app-main" tabIndex={-1}>
        <h1>IT helpdesk</h1>
        <p>Sign-in and tickets are coming in the next phases.</p>
      </main>
    </>
  );
}
