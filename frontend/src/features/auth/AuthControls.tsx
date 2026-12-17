import { useAuth } from "./authContext.ts";

/** Header area: sign-in state, with Sign in / Sign out buttons. */
export function AuthControls() {
  const { state, signIn, signOut } = useAuth();

  switch (state.status) {
    case "loading":
      return (
        <span className="auth-controls" role="status">
          Checking sign-in…
        </span>
      );
    case "signedIn":
      return (
        <span className="auth-controls">
          <span>
            Signed in as <strong>{state.username ?? "unknown user"}</strong>
          </span>
          <button type="button" className="button button--small" onClick={signOut}>
            Sign out
          </button>
        </span>
      );
    case "signedOut":
    case "error":
      return (
        <span className="auth-controls">
          {state.status === "error" && (
            <span className="auth-controls__error" role="alert">
              {state.message}
            </span>
          )}
          <button type="button" className="button button--small" onClick={signIn}>
            Sign in
          </button>
        </span>
      );
  }
}
