/**
 * OpenID Connect settings for the browser app (public client, Authorization Code + PKCE).
 *
 * Values come from VITE_OIDC_AUTHORITY / VITE_OIDC_CLIENT_ID. They are public (they
 * end up in the bundle); never put a client secret here. Only a development build
 * falls back to the local Keycloak from docker-compose.yml.
 */

import { InMemoryWebStorage, WebStorageStateStore, type UserManagerSettings } from "oidc-client-ts";

const DEV_AUTHORITY = "http://localhost:8180/realms/resolveiq";
const DEV_CLIENT_ID = "resolveiq-web";
export const SILENT_CALLBACK_PATH = "/silent-callback.html";

export interface OidcConfig {
  authority: string;
  clientId: string;
}

export interface OidcEnv {
  DEV: boolean;
  VITE_OIDC_AUTHORITY?: string | undefined;
  VITE_OIDC_CLIENT_ID?: string | undefined;
}

export class OidcConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "OidcConfigError";
  }
}

export function readOidcConfig(env: OidcEnv): OidcConfig {
  const authority = env.VITE_OIDC_AUTHORITY?.trim() || (env.DEV ? DEV_AUTHORITY : "");
  const clientId = env.VITE_OIDC_CLIENT_ID?.trim() || (env.DEV ? DEV_CLIENT_ID : "");
  const missing = [
    authority ? null : "VITE_OIDC_AUTHORITY",
    clientId ? null : "VITE_OIDC_CLIENT_ID",
  ].filter((name) => name !== null);
  if (missing.length > 0) {
    throw new OidcConfigError(`Sign-in is not configured: set ${missing.join(" and ")}.`);
  }
  if (!/^https?:\/\//.test(authority)) {
    throw new OidcConfigError("VITE_OIDC_AUTHORITY must start with http:// or https://.");
  }
  return { authority: authority.replace(/\/+$/, ""), clientId };
}

export function createUserManagerSettings(config: OidcConfig, origin: string): UserManagerSettings {
  return {
    authority: config.authority,
    client_id: config.clientId,
    redirect_uri: `${origin}/`,
    silent_redirect_uri: `${origin}${SILENT_CALLBACK_PATH}`,
    post_logout_redirect_uri: `${origin}/`,
    response_type: "code",
    scope: "openid",
    // Tokens live in memory only: a reload restores the session from Keycloak's SSO
    // cookie (silent sign-in), never from browser storage.
    userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
    // The short-lived PKCE verifier and state must survive the redirect to Keycloak,
    // so they use sessionStorage (oidc-client-ts default); they are not tokens.
    automaticSilentRenew: true,
    silentRequestTimeoutInSeconds: 5,
    // No session-status iframe polling; the refresh token rotation detects logouts.
    monitorSession: false,
    // Profile details come from our API (/me), not the userinfo endpoint.
    loadUserInfo: false,
  };
}
