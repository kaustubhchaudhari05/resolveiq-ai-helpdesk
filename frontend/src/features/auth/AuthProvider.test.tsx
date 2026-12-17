import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { apiRequest } from "../../lib/api/client.ts";
import { FakeAuthClient, session } from "../../test/fakeAuthClient.ts";
import { AuthControls } from "./AuthControls.tsx";
import { AuthProvider } from "./AuthProvider.tsx";

function renderAuth(client: FakeAuthClient) {
  return render(
    <StrictMode>
      <AuthProvider client={client}>
        <AuthControls />
      </AuthProvider>
    </StrictMode>,
  );
}

function stubFetch() {
  const fetchMock = vi.fn(() => Promise.resolve(new Response("{}", { status: 200 })));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function sentHeaders(fetchMock: ReturnType<typeof stubFetch>): Record<string, string> {
  const call = fetchMock.mock.calls[0] as unknown as [string, RequestInit] | undefined;
  return (call?.[1].headers ?? {}) as Record<string, string>;
}

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

describe("AuthProvider", () => {
  it("shows a loading state, then restores an existing session", async () => {
    const client = new FakeAuthClient();
    client.restoreResult = session("alice.admin");

    renderAuth(client);

    expect(screen.getByRole("status")).toHaveTextContent("Checking sign-in…");
    expect(await screen.findByText("alice.admin")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
  });

  it("offers sign-in when there is no session", async () => {
    const client = new FakeAuthClient();
    const user = userEvent.setup();
    renderAuth(client);

    await user.click(await screen.findByRole("button", { name: "Sign in" }));

    expect(client.signIn).toHaveBeenCalledTimes(1);
  });

  it("reports an unreachable Keycloak and still offers sign-in", async () => {
    const client = new FakeAuthClient();
    client.restoreResult = new Error("timeout");

    renderAuth(client);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Sign-in is unavailable right now.",
    );
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("completes a sign-in redirect once and cleans the URL", async () => {
    window.history.replaceState(null, "", "/?code=abc&state=xyz");
    const client = new FakeAuthClient();
    client.completeResult = session("sam.agent");

    renderAuth(client);

    expect(await screen.findByText("sam.agent")).toBeInTheDocument();
    // StrictMode runs effects twice; the one-time code must be exchanged only once.
    expect(client.completeSignIn).toHaveBeenCalledTimes(1);
    expect(client.completeSignIn).toHaveBeenCalledWith(
      "http://localhost:3000/?code=abc&state=xyz",
    );
    expect(client.restoreSession).not.toHaveBeenCalled();
    expect(window.location.search).toBe("");
  });

  it("reports a failed sign-in redirect and cleans the URL", async () => {
    window.history.replaceState(null, "", "/?error=access_denied&state=xyz");
    const client = new FakeAuthClient();
    client.completeResult = new Error("access_denied");

    renderAuth(client);

    expect(await screen.findByRole("alert")).toHaveTextContent("Sign-in failed.");
    expect(window.location.search).toBe("");
  });

  it("sends the access token with API requests only while signed in", async () => {
    const client = new FakeAuthClient();
    client.restoreResult = session("alice.admin", "secret-token");
    const fetchMock = stubFetch();
    const user = userEvent.setup();
    renderAuth(client);
    await screen.findByText("alice.admin");

    await apiRequest("/me");
    expect(sentHeaders(fetchMock).Authorization).toBe("Bearer secret-token");

    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(client.signOut).toHaveBeenCalled();
    fetchMock.mockClear();
    await apiRequest("/health");
    expect(sentHeaders(fetchMock).Authorization).toBeUndefined();
  });

  it("uses refreshed tokens and signs out when the session ends", async () => {
    const client = new FakeAuthClient();
    client.restoreResult = session("alice.admin", "token-1");
    const fetchMock = stubFetch();
    renderAuth(client);
    await screen.findByText("alice.admin");

    act(() => {
      client.emit(session("alice.admin", "token-2"));
    });
    await apiRequest("/me");
    expect(sentHeaders(fetchMock).Authorization).toBe("Bearer token-2");

    act(() => {
      client.emit(null);
    });
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("never writes tokens to browser storage", async () => {
    const client = new FakeAuthClient();
    client.restoreResult = session("alice.admin", "secret-token");
    renderAuth(client);
    await screen.findByText("alice.admin");

    const stored: string[] = [];
    for (const storage of [window.localStorage, window.sessionStorage]) {
      for (let index = 0; index < storage.length; index += 1) {
        const key = storage.key(index);
        if (key !== null) stored.push(key, storage.getItem(key) ?? "");
      }
    }
    expect(stored.join(" ")).not.toContain("secret-token");
  });
});
