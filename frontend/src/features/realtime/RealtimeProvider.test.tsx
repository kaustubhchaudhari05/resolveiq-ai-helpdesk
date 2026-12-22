import { act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AuthContext, type AuthContextValue } from "../auth/authContext.ts";
import {
  OrganizationContext,
  type OrganizationContextValue,
} from "../organizations/organizationContext.ts";
import type { RealtimeConnection, RealtimeOptions } from "./realtimeConnection.ts";
import { useRealtimeEvent, useRealtimeLive } from "./realtimeContext.ts";
import { RealtimeProvider } from "./RealtimeProvider.tsx";

function fakeConnection() {
  const connection = { start: vi.fn(), stop: vi.fn(), reauthenticate: vi.fn() };
  let options: RealtimeOptions | null = null;
  const create = vi.fn((given: RealtimeOptions) => {
    options = given;
    return connection as unknown as RealtimeConnection;
  });
  const current = () => {
    if (options === null) throw new Error("not created");
    return options;
  };
  return { connection, create, current };
}

function Listener({ onTicket }: { onTicket: (number: number | null) => void }) {
  const live = useRealtimeLive();
  useRealtimeEvent(["ticket.changed"], (event) => {
    onTicket(event.type === "resync" ? null : event.ticketNumber);
  });
  return <p>{live ? "live" : "not live"}</p>;
}

function setup() {
  const fake = fakeConnection();
  const reload = vi.fn();
  const onTicket = vi.fn();
  const organizations = { reload } as unknown as OrganizationContextValue;
  const auth = (username: string): AuthContextValue => ({
    state: { status: "signedIn", username },
    signIn: vi.fn(),
    signOut: vi.fn(),
  });
  const tree = (value: AuthContextValue) => (
    <AuthContext value={value}>
      <OrganizationContext value={organizations}>
        <RealtimeProvider organizationId="org-1" createConnection={fake.create}>
          <Listener onTicket={onTicket} />
        </RealtimeProvider>
      </OrganizationContext>
    </AuthContext>
  );
  const view = render(tree(auth("alice")));
  const rerender = () => {
    view.rerender(tree(auth("alice")));
  };
  return { ...fake, reload, onTicket, rerender, view };
}

describe("RealtimeProvider", () => {
  it("connects for the organization and reports when live", () => {
    const { connection, create, current } = setup();

    expect(create).toHaveBeenCalledOnce();
    expect(current().organizationId).toBe("org-1");
    expect(connection.start).toHaveBeenCalledOnce();
    expect(screen.getByText("not live")).toBeInTheDocument();

    act(() => {
      current().onStatus("live");
    });
    expect(screen.getByText("live")).toBeInTheDocument();
  });

  it("hands subscribed events to pages", () => {
    const { current, onTicket } = setup();

    act(() => {
      current().onEvent({ type: "ticket.changed", ticketNumber: 5, updatedAt: "t" });
      current().onEvent({ type: "ai_analysis.changed", ticketNumber: 5, status: "RUNNING" });
      current().onEvent({ type: "resync" });
    });

    expect(onTicket.mock.calls).toEqual([[5], [null]]);
  });

  it("reloads memberships when they change or access ends", () => {
    const { current, reload } = setup();

    act(() => {
      current().onEvent({ type: "membership.changed" });
      current().onForbidden();
    });

    expect(reload).toHaveBeenCalledTimes(2);
  });

  it("re-authenticates after a token refresh and closes on unmount", () => {
    const { connection, rerender, view } = setup();

    const before = connection.reauthenticate.mock.calls.length;
    rerender(); // a new auth state object, as after a silent token renewal
    expect(connection.reauthenticate).toHaveBeenCalledTimes(before + 1);

    view.unmount();
    expect(connection.stop).toHaveBeenCalledOnce();
  });
});
