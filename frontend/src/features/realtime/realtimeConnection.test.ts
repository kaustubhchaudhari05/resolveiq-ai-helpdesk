import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  CLOSE_FORBIDDEN,
  RealtimeConnection,
  realtimeUrl,
  reconnectDelay,
  SILENCE_TIMEOUT_MS,
  type RealtimeOptions,
  type RealtimeStatus,
} from "./realtimeConnection.ts";
import { parseServerMessage, type RealtimeEvent } from "./realtimeEvents.ts";

/** Just enough of a WebSocket: tests drive open/message/close by hand. */
class FakeSocket extends EventTarget {
  readyState: number = WebSocket.CONNECTING;
  sent: unknown[] = [];
  closedWith: number | null = null;

  constructor(readonly url: string) {
    super();
  }

  send(data: string) {
    this.sent.push(JSON.parse(data));
  }

  close(code: number) {
    this.closedWith = code;
    this.readyState = WebSocket.CLOSED;
  }

  open() {
    this.readyState = WebSocket.OPEN;
    this.dispatchEvent(new Event("open"));
  }

  receive(message: unknown) {
    const data = typeof message === "string" ? message : JSON.stringify(message);
    this.dispatchEvent(new MessageEvent("message", { data }));
  }

  serverClose(code: number) {
    this.readyState = WebSocket.CLOSED;
    this.dispatchEvent(new CloseEvent("close", { code }));
  }
}

let sockets: FakeSocket[];
let token: string | null;
let events: RealtimeEvent[];
let statuses: RealtimeStatus[];
let onForbidden: ReturnType<typeof vi.fn<() => void>>;

function connect(overrides: Partial<RealtimeOptions> = {}) {
  const connection = new RealtimeConnection({
    organizationId: "org-1",
    getToken: () => token,
    onEvent: (event) => events.push(event),
    onStatus: (status) => statuses.push(status),
    onForbidden,
    url: "ws://test/api/v1/ws",
    random: () => 0,
    createSocket: (url) => {
      const socket = new FakeSocket(url);
      sockets.push(socket);
      return socket as unknown as WebSocket;
    },
    ...overrides,
  });
  connection.start();
  return connection;
}

function latest(): FakeSocket {
  const socket = sockets.at(-1);
  if (socket === undefined) throw new Error("no socket");
  return socket;
}

function goLive(socket = latest()) {
  socket.open();
  socket.receive({ type: "ready" });
}

beforeEach(() => {
  vi.useFakeTimers();
  sockets = [];
  token = "token-1";
  events = [];
  statuses = [];
  onForbidden = vi.fn<() => void>();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("RealtimeConnection", () => {
  it("authenticates with the token in the first message, not the URL", () => {
    connect();
    goLive();

    expect(latest().url).toBe("ws://test/api/v1/ws");
    expect(latest().sent).toEqual([{ type: "auth", token: "token-1", organizationId: "org-1" }]);
    expect(statuses).toEqual(["connecting", "live"]);
  });

  it("answers pings and passes events on", () => {
    connect();
    goLive();

    latest().receive({ type: "ping" });
    latest().receive({ type: "ticket.changed", ticketNumber: 3, updatedAt: "t" });
    latest().receive("not json");
    latest().receive({ type: "ticket.changed", ticketNumber: "3" });

    expect(latest().sent.at(-1)).toEqual({ type: "pong" });
    expect(events).toEqual([{ type: "ticket.changed", ticketNumber: 3, updatedAt: "t" }]);
  });

  it("sends a refreshed token once", () => {
    const connection = connect();
    goLive();

    connection.reauthenticate(); // same token: nothing sent
    token = "token-2";
    connection.reauthenticate();
    connection.reauthenticate();

    expect(latest().sent).toEqual([
      { type: "auth", token: "token-1", organizationId: "org-1" },
      { type: "auth", token: "token-2", organizationId: "org-1" },
    ]);
  });

  it("reconnects with backoff and asks pages to reload", () => {
    connect();
    goLive();

    latest().serverClose(1006);
    expect(statuses.at(-1)).toBe("offline");
    vi.advanceTimersByTime(999);
    expect(sockets).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(sockets).toHaveLength(2);

    latest().serverClose(1006); // fails again before ready: waits longer
    vi.advanceTimersByTime(1_999);
    expect(sockets).toHaveLength(2);
    vi.advanceTimersByTime(1);
    goLive();

    expect(events).toEqual([{ type: "resync" }]);
    expect(statuses.at(-1)).toBe("live");
  });

  it("stops for good when the user is no longer a member", () => {
    connect();
    goLive();

    latest().serverClose(CLOSE_FORBIDDEN);
    vi.advanceTimersByTime(60_000);

    expect(onForbidden).toHaveBeenCalledOnce();
    expect(sockets).toHaveLength(1);
    expect(statuses.at(-1)).toBe("offline");
  });

  it("waits for a token before authenticating", () => {
    token = null;
    connect();

    latest().open();
    expect(latest().sent).toEqual([]);
    expect(latest().closedWith).toBe(1000);
    latest().serverClose(1000);

    token = "token-1";
    vi.advanceTimersByTime(1_000);
    goLive();
    expect(latest().sent).toEqual([{ type: "auth", token: "token-1", organizationId: "org-1" }]);
  });

  it("drops a silent connection and connects again", () => {
    connect();
    goLive();

    vi.advanceTimersByTime(SILENCE_TIMEOUT_MS);
    expect(sockets[0]?.closedWith).toBe(4000);
    vi.advanceTimersByTime(1_000);

    expect(sockets).toHaveLength(2);
  });

  it("closes and stays closed when stopped", () => {
    const connection = connect();
    goLive();

    connection.stop();
    latest().serverClose(1000);
    vi.advanceTimersByTime(60_000);

    expect(latest().closedWith).toBe(1000);
    expect(sockets).toHaveLength(1);
    expect(statuses.at(-1)).toBe("offline");
  });
});

describe("helpers", () => {
  it("backs off up to 30 seconds with jitter", () => {
    expect([0, 1, 2, 3, 4, 9].map((attempt) => reconnectDelay(attempt, () => 0))).toEqual([
      1_000, 2_000, 5_000, 10_000, 30_000, 30_000,
    ]);
    expect(reconnectDelay(0, () => 1)).toBe(1_200);
  });

  it("uses wss on https pages", () => {
    expect(realtimeUrl({ protocol: "https:", host: "help.example" } as Location)).toBe(
      "wss://help.example/api/v1/ws",
    );
    expect(realtimeUrl({ protocol: "http:", host: "localhost:5173" } as Location)).toBe(
      "ws://localhost:5173/api/v1/ws",
    );
  });

  it("parses only known, well-formed messages", () => {
    expect(parseServerMessage('{"type":"membership.changed"}')).toEqual({
      type: "membership.changed",
    });
    expect(
      parseServerMessage(
        '{"type":"knowledge_document.changed","documentId":"d","indexStatus":null}',
      ),
    ).toEqual({ type: "knowledge_document.changed", documentId: "d", indexStatus: null });
    expect(parseServerMessage('{"type":"incident.changed","incidentNumber":3}')).toEqual({
      type: "incident.changed",
      incidentNumber: 3,
    });
    expect(parseServerMessage('{"type":"incident.changed","incidentNumber":"3"}')).toBeNull();
    expect(parseServerMessage('{"type":"resync"}')).toBeNull();
    expect(parseServerMessage('{"type":"ticket.commented","ticketNumber":1}')).toBeNull();
    expect(parseServerMessage("[1]")).toBeNull();
  });
});
