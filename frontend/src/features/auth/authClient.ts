/**
 * Adapter around oidc-client-ts. The rest of the app depends only on AuthClient,
 * so tests use a fake and the OIDC library stays in this file.
 */

import { ErrorResponse, UserManager, type User, type UserManagerSettings } from "oidc-client-ts";

export interface AuthSession {
  accessToken: string;
  /** Seconds since the epoch. */
  expiresAt: number | null;
  username: string | null;
}

export interface AuthClient {
  /** Navigates to Keycloak's sign-in page. */
  signIn(): Promise<void>;
  /** Finishes a sign-in redirect (the URL contains `code`/`error` and `state`). */
  completeSignIn(url: string): Promise<AuthSession>;
  /** Signs in without UI if Keycloak still has a session; null if it does not. */
  restoreSession(): Promise<AuthSession | null>;
  /** Ends the Keycloak session and returns to the app. */
  signOut(): Promise<void>;
  /** Subscribe to new tokens (sign-in, refresh); returns an unsubscribe function. */
  onSessionChanged(listener: (session: AuthSession | null) => void): () => void;
}

/** Errors meaning "no session" rather than "something broke". */
const NO_SESSION_ERRORS = new Set([
  "login_required",
  "interaction_required",
  "consent_required",
  "account_selection_required",
]);

function toSession(user: User): AuthSession {
  const username = user.profile.preferred_username;
  return {
    accessToken: user.access_token,
    expiresAt: user.expires_at ?? null,
    username: typeof username === "string" ? username : null,
  };
}

export function isAuthCallbackUrl(url: string): boolean {
  const params = new URL(url).searchParams;
  return params.has("state") && (params.has("code") || params.has("error"));
}

export class OidcAuthClient implements AuthClient {
  private readonly manager: UserManager;

  constructor(settings: UserManagerSettings) {
    this.manager = new UserManager(settings);
  }

  async signIn(): Promise<void> {
    await this.manager.signinRedirect();
  }

  async completeSignIn(url: string): Promise<AuthSession> {
    const user = await this.manager.signinRedirectCallback(url);
    return toSession(user);
  }

  async restoreSession(): Promise<AuthSession | null> {
    try {
      const user = await this.manager.signinSilent();
      return user ? toSession(user) : null;
    } catch (error) {
      if (error instanceof ErrorResponse && NO_SESSION_ERRORS.has(error.error ?? "")) {
        return null;
      }
      throw error;
    }
  }

  async signOut(): Promise<void> {
    const user = await this.manager.getUser();
    await this.manager.removeUser();
    // id_token_hint lets Keycloak end the session without asking for confirmation.
    await this.manager.signoutRedirect(user?.id_token ? { id_token_hint: user.id_token } : {});
  }

  onSessionChanged(listener: (session: AuthSession | null) => void): () => void {
    const loaded = (user: User) => {
      listener(toSession(user));
    };
    const ended = () => {
      listener(null);
    };
    const renewFailed = () => {
      // Refresh failed (session ended in Keycloak, or Keycloak unreachable): drop the
      // tokens; the user signs in again.
      void this.manager.removeUser();
    };
    this.manager.events.addUserLoaded(loaded);
    this.manager.events.addUserUnloaded(ended);
    this.manager.events.addAccessTokenExpired(ended);
    this.manager.events.addSilentRenewError(renewFailed);
    return () => {
      this.manager.events.removeUserLoaded(loaded);
      this.manager.events.removeUserUnloaded(ended);
      this.manager.events.removeAccessTokenExpired(ended);
      this.manager.events.removeSilentRenewError(renewFailed);
    };
  }
}
