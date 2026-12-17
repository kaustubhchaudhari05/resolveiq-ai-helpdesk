import { InMemoryWebStorage, WebStorageStateStore } from "oidc-client-ts";
import { describe, expect, it } from "vitest";

import { OidcConfigError, createUserManagerSettings, readOidcConfig } from "./oidcConfig.ts";

describe("readOidcConfig", () => {
  it("falls back to the local Keycloak in development", () => {
    expect(readOidcConfig({ DEV: true })).toEqual({
      authority: "http://localhost:8180/realms/resolveiq",
      clientId: "resolveiq-web",
    });
  });

  it("uses the environment values and strips a trailing slash", () => {
    const config = readOidcConfig({
      DEV: true,
      VITE_OIDC_AUTHORITY: " https://id.example/realms/r/ ",
      VITE_OIDC_CLIENT_ID: "web",
    });
    expect(config).toEqual({ authority: "https://id.example/realms/r", clientId: "web" });
  });

  it("requires both values in a production build", () => {
    expect(() => readOidcConfig({ DEV: false, VITE_OIDC_AUTHORITY: "" })).toThrow(
      new OidcConfigError(
        "Sign-in is not configured: set VITE_OIDC_AUTHORITY and VITE_OIDC_CLIENT_ID.",
      ),
    );
  });

  it("rejects an authority without http(s)", () => {
    expect(() =>
      readOidcConfig({ DEV: false, VITE_OIDC_AUTHORITY: "id.example", VITE_OIDC_CLIENT_ID: "w" }),
    ).toThrow(OidcConfigError);
  });
});

describe("createUserManagerSettings", () => {
  const settings = createUserManagerSettings(
    { authority: "http://localhost:8180/realms/resolveiq", clientId: "resolveiq-web" },
    "http://localhost:5173",
  );

  it("uses the authorization code flow with the app's own URLs", () => {
    expect(settings.response_type).toBe("code");
    expect(settings.redirect_uri).toBe("http://localhost:5173/");
    expect(settings.silent_redirect_uri).toBe("http://localhost:5173/silent-callback.html");
    expect(settings.post_logout_redirect_uri).toBe("http://localhost:5173/");
  });

  it("keeps tokens in memory only", () => {
    const store = settings.userStore;
    expect(store).toBeInstanceOf(WebStorageStateStore);
    // The store's backing storage is private; check it is not local/sessionStorage.
    const backing = (store as unknown as { _store: unknown })._store;
    expect(backing).toBeInstanceOf(InMemoryWebStorage);
  });

  it("renews tokens automatically without polling the session", () => {
    expect(settings.automaticSilentRenew).toBe(true);
    expect(settings.monitorSession).toBe(false);
  });
});
