import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";

import { useApiQuery } from "../../hooks/useApiQuery.ts";
import {
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from "../../services/notificationService.ts";
import type { AppNotification } from "../../types/notification.ts";
import { useOrganizations } from "../organizations/organizationContext.ts";
import { useRealtimeEvent, useRealtimeLive } from "../realtime/realtimeContext.ts";
import { formatDateTime } from "../tickets/labels.ts";
import { describeNotification, unreadBadge } from "./notificationText.ts";

export const BELL_PAGE_SIZE = 20;
/** While the realtime socket is down, the unread count is refreshed this often. */
export const BELL_POLL_MS = 60_000;

/** Header bell for the selected organization; renders nothing without one. */
export function NotificationBell() {
  const { current } = useOrganizations();
  if (current === null) return null;
  return <Bell key={current.organizationId} organizationId={current.organizationId} />;
}

function Bell({ organizationId }: { organizationId: string }) {
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  const panelId = useId();
  const container = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const live = useRealtimeLive();
  const query = useApiQuery(`${organizationId}/notifications`, (signal) =>
    listNotifications(organizationId, { pageSize: BELL_PAGE_SIZE }, signal),
  );
  const { state, reload } = query;
  useRealtimeEvent(["notification.created"], reload);

  useEffect(() => {
    if (live) return;
    const timer = setInterval(reload, BELL_POLL_MS);
    return () => {
      clearInterval(timer);
    };
  }, [live, reload]);

  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {
      if (!container.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  const close = () => {
    setOpen(false);
    button.current?.focus();
  };

  const run = (action: Promise<void>) => {
    setFailed(false);
    action.then(reload, () => {
      setFailed(true);
    });
  };

  const openItem = (item: AppNotification) => {
    setOpen(false);
    if (item.readAt === null) run(markNotificationRead(organizationId, item.id));
  };

  const unread = state.status === "loaded" ? state.data.unreadCount : 0;
  const badge = unreadBadge(unread);
  const label = unread > 0 ? `Notifications, ${String(unread)} unread` : "Notifications";

  return (
    <div
      className="notification-bell"
      ref={container}
      onKeyDown={(event) => {
        if (event.key === "Escape" && open) {
          event.stopPropagation();
          close();
        }
      }}
    >
      <button
        ref={button}
        type="button"
        className="button button--small notification-bell__button"
        aria-label={label}
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => {
          setOpen((value) => !value);
        }}
      >
        <span aria-hidden="true">🔔</span>
        {badge !== null && (
          <span className="notification-bell__badge" aria-hidden="true">
            {badge}
          </span>
        )}
      </button>
      {open && (
        <div id={panelId} className="notification-panel" role="region" aria-label="Notifications">
          <div className="notification-panel__head">
            <strong>Notifications</strong>
            {unread > 0 && (
              <button
                type="button"
                className="button button--small"
                onClick={() => {
                  run(markAllNotificationsRead(organizationId));
                }}
              >
                Mark all as read
              </button>
            )}
          </div>
          {failed && (
            <p className="notification-panel__note" role="alert">
              That did not work. Please try again.
            </p>
          )}
          {state.status === "loading" && <p role="status">Loading notifications…</p>}
          {state.status === "error" && (
            <p className="notification-panel__note" role="alert">
              Notifications could not be loaded.{" "}
              <button type="button" className="button button--small" onClick={reload}>
                Retry
              </button>
            </p>
          )}
          {state.status === "loaded" && state.data.items.length === 0 && (
            <p className="notification-panel__note">No notifications yet.</p>
          )}
          {state.status === "loaded" && state.data.items.length > 0 && (
            <ul className="notification-list">
              {state.data.items.map((item) => (
                <li key={item.id}>
                  <Link
                    to={`/tickets/${String(item.ticketNumber)}`}
                    className={
                      item.readAt === null
                        ? "notification-item notification-item--unread"
                        : "notification-item"
                    }
                    onClick={() => {
                      openItem(item);
                    }}
                  >
                    <span>
                      {describeNotification(item)}
                      {item.readAt === null && <span className="visually-hidden"> (unread)</span>}
                    </span>
                    <span className="notification-item__title">{item.ticketTitle}</span>
                    <time className="notification-item__time" dateTime={item.createdAt}>
                      {formatDateTime(item.createdAt)}
                    </time>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
