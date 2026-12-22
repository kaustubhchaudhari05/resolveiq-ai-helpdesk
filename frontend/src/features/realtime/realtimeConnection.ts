import { parseServerMessage, type RealtimeEvent } from "./realtimeEvents.ts";

export const REALTIME_PATH = "/api/v1/ws";
/** Waits before reconnecting (then 30 s each time), with up to 20 % jitter. */
export const RECONNECT_DELAYS_MS = [1_000, 2_000, 5_000, 10_000, 30_000] as const;
/** The server pings every 25 s; silence for this long means the link is dead. */
export const SILENCE_TIMEOUT_MS = 60_000;

/** Close codes from the server (see backend app/api/routes/realtime.py). */
export const CLOSE_FORBIDDEN = 4403;

export type RealtimeStatus = "connecting" | "live" | "offline";

export interface RealtimeOptions {
  organizationId: string;
  /** The current access token; read on every (re)authentication. */
  getToken: () => string | null;
  onEvent: (event: RealtimeEvent) => void;
  onStatus: (status: RealtimeStatus) => void;
  /** The user is no longer a member of the organization (no reconnect). */
  onForbidden: () => void;
  url?: string;
  createSocket?: (url: string) => WebSocket;
  random?: () => number;
}

export function realtimeUrl(location: Location = window.location): string {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${location.host}${REALTIME_PATH}`;
}

export function reconnectDelay(attempt: number, random: () => number = Math.random): number {
  const base = RECONNECT_DELAYS_MS[Math.min(attempt, RECONNECT_DELAYS_MS.length - 1)] ?? 30_000;
  return Math.round(base * (1 + 0.2 * random()));
}

/**
 * One organization's realtime socket: authenticates with the access token in
 * the first message (never in the URL), answers pings, re-authenticates when
 * the token changes, and reconnects with backoff. After a reconnect it emits
 * `resync` so pages reload what they show.
 */
export class RealtimeConnection {
  private socket: WebSocket | null = null;
  private status: RealtimeStatus = "offline";
  private stopped = true;
  private attempt = 0;
  private wasLive = false;
  private sentToken: string | null = null;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private silenceTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(private readonly options: RealtimeOptions) {}

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    this.connect();
  }

  stop(): void {
    this.stopped = true;
    this.clearTimers();
    const socket = this.socket;
    this.socket = null;
    socket?.close(1000);
    this.setStatus("offline");
  }

  /** Sends the current token again if it changed (after a token refresh). */
  reauthenticate(): void {
    if (this.socket?.readyState !== WebSocket.OPEN) return;
    const token = this.options.getToken();
    if (token === null || token === this.sentToken) return;
    this.sendAuth(this.socket, token);
  }

  private connect(): void {
    this.setStatus("connecting");
    const url = this.options.url ?? realtimeUrl();
    let socket: WebSocket;
    try {
      socket = (this.options.createSocket ?? ((u) => new WebSocket(u)))(url);
    } catch {
      this.scheduleReconnect();
      return;
    }
    this.socket = socket;
    socket.addEventListener("open", () => {
      if (socket !== this.socket) return;
      const token = this.options.getToken();
      if (token === null) {
        socket.close(1000);
        return;
      }
      this.sendAuth(socket, token);
      this.resetSilenceTimer(socket);
    });
    socket.addEventListener("message", (message: MessageEvent<unknown>) => {
      if (socket !== this.socket || typeof message.data !== "string") return;
      this.resetSilenceTimer(socket);
      this.handle(socket, message.data);
    });
    socket.addEventListener("close", (event: CloseEvent) => {
      if (socket !== this.socket) return;
      this.socket = null;
      this.clearTimers();
      if (this.stopped) return;
      if (event.code === CLOSE_FORBIDDEN) {
        this.stopped = true;
        this.setStatus("offline");
        this.options.onForbidden();
        return;
      }
      this.scheduleReconnect();
    });
  }

  private handle(socket: WebSocket, text: string): void {
    const message = parseServerMessage(text);
    if (message === null) return;
    switch (message.type) {
      case "ready":
        this.attempt = 0;
        if (this.status !== "live") {
          this.setStatus("live");
          if (this.wasLive) this.options.onEvent({ type: "resync" });
          this.wasLive = true;
        }
        return;
      case "ping":
        socket.send(JSON.stringify({ type: "pong" }));
        return;
      default:
        this.options.onEvent(message);
    }
  }

  private sendAuth(socket: WebSocket, token: string): void {
    this.sentToken = token;
    socket.send(
      JSON.stringify({ type: "auth", token, organizationId: this.options.organizationId }),
    );
  }

  private scheduleReconnect(): void {
    this.setStatus("offline");
    const delay = reconnectDelay(this.attempt, this.options.random);
    this.attempt += 1;
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      if (!this.stopped) this.connect();
    }, delay);
  }

  private resetSilenceTimer(socket: WebSocket): void {
    if (this.silenceTimer !== null) clearTimeout(this.silenceTimer);
    this.silenceTimer = setTimeout(() => {
      // No ping for too long: give up on this socket now (a dead link can take
      // minutes to report its close) and connect again.
      if (socket !== this.socket) return;
      this.socket = null;
      this.clearTimers();
      socket.close(4000);
      if (!this.stopped) this.scheduleReconnect();
    }, SILENCE_TIMEOUT_MS);
  }

  private clearTimers(): void {
    if (this.retryTimer !== null) clearTimeout(this.retryTimer);
    if (this.silenceTimer !== null) clearTimeout(this.silenceTimer);
    this.retryTimer = null;
    this.silenceTimer = null;
  }

  private setStatus(status: RealtimeStatus): void {
    if (status === this.status) return;
    this.status = status;
    this.options.onStatus(status);
  }
}
