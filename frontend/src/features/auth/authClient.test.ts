import { ErrorResponse, User, UserManager } from "oidc-client-ts";
import { describe, expect, it, vi } from "vitest";

import { OidcAuthClient, isAuthCallbackUrl } from "./authClient.ts";
import { createUserManagerSettings } from "./oidcConfig.ts";

const settings = createUserManagerSettings(
  { authority: "http://keycloak.test/realms/resolveiq", clientId: "resolveiq-web" },
  "http://localhost:5173",
);

function user(): User {
  return new User({
    access_token: "access-1",
    id_token: "id-1",
    token_type: "Bearer",
    profile: { sub: "s", iss: "i", aud: "a", exp: 0, iat: 0, preferred_username: "alice" },
    expires_at: 1_900_000_000,
  });
}

describe("isAuthCallbackUrl", () => {
  it.each([
    ["http://localhost:5173/?code=abc&state=xyz", true],
    ["http://localhost:5173/?error=access_denied&state=xyz", true],
    ["http://localhost:5173/", false],
    ["http://localhost:5173/?code=abc", false],
    ["http://localhost:5173/?state=xyz", false],
  ])("%s -> %s", (url, expected) => {
    expect(isAuthCallbackUrl(url)).toBe(expected);
  });
});

describe("OidcAuthClient.restoreSession", () => {
  it("returns the session when Keycloak still has one", async () => {
    vi.spyOn(UserManager.prototype, "signinSilent").mockResolvedValue(user());

    const result = await new OidcAuthClient(settings).restoreSession();

    expect(result).toEqual({ accessToken: "access-1", expiresAt: 1_900_000_000, username: "alice" });
  });

  it("returns null when there is no Keycloak session", async () => {
    vi.spyOn(UserManager.prototype, "signinSilent").mockRejectedValue(
      new ErrorResponse({ error: "login_required" }),
    );

    expect(await new OidcAuthClient(settings).restoreSession()).toBeNull();
  });

  it("rethrows other failures (e.g. Keycloak unreachable)", async () => {
    vi.spyOn(UserManager.prototype, "signinSilent").mockRejectedValue(new Error("timeout"));

    await expect(new OidcAuthClient(settings).restoreSession()).rejects.toThrow("timeout");
  });
});

describe("OidcAuthClient.signOut", () => {
  it("drops local tokens and ends the Keycloak session with an id_token_hint", async () => {
    vi.spyOn(UserManager.prototype, "getUser").mockResolvedValue(user());
    const remove = vi.spyOn(UserManager.prototype, "removeUser").mockResolvedValue();
    const redirect = vi.spyOn(UserManager.prototype, "signoutRedirect").mockResolvedValue();

    await new OidcAuthClient(settings).signOut();

    expect(remove).toHaveBeenCalled();
    expect(redirect).toHaveBeenCalledWith({ id_token_hint: "id-1" });
  });
});
