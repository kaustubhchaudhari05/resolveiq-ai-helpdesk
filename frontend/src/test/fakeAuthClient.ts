import { vi } from "vitest";

import type { AuthClient, AuthSession } from "../features/auth/authClient.ts";

export function session(username = "alice.admin", accessToken = "token-1"): AuthSession {
  return { accessToken, expiresAt: null, username };
}

/** An AuthClient for tests: no Keycloak, no redirects. */
export class FakeAuthClient implements AuthClient {
  private listeners = new Set<(session: AuthSession | null) => void>();

  restoreResult: AuthSession | null | Error = null;
  completeResult: AuthSession | Error = session();

  signIn = vi.fn(() => Promise.resolve());
  signOut = vi.fn(() => {
    this.emit(null);
    return Promise.resolve();
  });
  restoreSession = vi.fn(() =>
    this.restoreResult instanceof Error
      ? Promise.reject(this.restoreResult)
      : Promise.resolve(this.restoreResult),
  );
  completeSignIn = vi.fn<(url: string) => Promise<AuthSession>>(() =>
    this.completeResult instanceof Error
      ? Promise.reject(this.completeResult)
      : Promise.resolve(this.completeResult),
  );

  onSessionChanged(listener: (session: AuthSession | null) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  /** Simulates a token refresh or a session ending. */
  emit(value: AuthSession | null): void {
    for (const listener of this.listeners) listener(value);
  }
}
