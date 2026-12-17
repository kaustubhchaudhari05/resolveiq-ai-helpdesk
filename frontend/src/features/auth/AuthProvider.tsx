import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { setAccessTokenProvider } from "../../lib/api/client.ts";
import { isAuthCallbackUrl, type AuthClient, type AuthSession } from "./authClient.ts";
import { AuthContext, type AuthContextValue, type AuthState } from "./authContext.ts";

const SIGN_IN_FAILED = "Sign-in failed. Please try again.";
const SIGN_IN_UNAVAILABLE = "Sign-in is unavailable right now. Please try again shortly.";

type StartResult = { ok: true; session: AuthSession | null } | { ok: false; message: string };

/** Finish a redirect sign-in if the URL is a callback, otherwise try a silent sign-in. */
async function startSession(client: AuthClient): Promise<StartResult> {
  const url = window.location.href;
  const isCallback = isAuthCallbackUrl(url);
  try {
    const session = isCallback ? await client.completeSignIn(url) : await client.restoreSession();
    return { ok: true, session };
  } catch {
    // A failed callback (cancelled, expired or tampered state) vs. Keycloak unreachable.
    return { ok: false, message: isCallback ? SIGN_IN_FAILED : SIGN_IN_UNAVAILABLE };
  } finally {
    if (isCallback) {
      // Remove code/state from the address bar and history, success or not.
      window.history.replaceState(window.history.state, "", window.location.pathname);
    }
  }
}

export function AuthProvider({ client, children }: { client: AuthClient; children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading" });
  // Latest token, read by the API client on each request; never written to storage.
  const sessionRef = useRef<AuthSession | null>(null);
  // StrictMode runs effects twice; a sign-in callback must be completed only once.
  const startRef = useRef<Promise<StartResult> | null>(null);

  const applySession = useCallback((session: AuthSession | null) => {
    sessionRef.current = session;
    setState(session ? { status: "signedIn", username: session.username } : { status: "signedOut" });
  }, []);

  useEffect(() => {
    setAccessTokenProvider(() => sessionRef.current?.accessToken ?? null);
    return () => {
      setAccessTokenProvider(null);
    };
  }, []);

  useEffect(() => client.onSessionChanged(applySession), [client, applySession]);

  useEffect(() => {
    let active = true;
    startRef.current ??= startSession(client);
    void startRef.current.then((result) => {
      if (!active) return;
      if (result.ok) {
        applySession(result.session);
      } else {
        sessionRef.current = null;
        setState({ status: "error", message: result.message });
      }
    });
    return () => {
      active = false;
    };
  }, [client, applySession]);

  const signIn = useCallback(() => {
    client.signIn().catch(() => {
      setState({ status: "error", message: SIGN_IN_UNAVAILABLE });
    });
  }, [client]);

  const signOut = useCallback(() => {
    sessionRef.current = null;
    client.signOut().catch(() => {
      // Keycloak unreachable: the local tokens are gone already.
      setState({ status: "signedOut" });
    });
  }, [client]);

  const value = useMemo<AuthContextValue>(
    () => ({ state, signIn, signOut }),
    [state, signIn, signOut],
  );
  return <AuthContext value={value}>{children}</AuthContext>;
}
