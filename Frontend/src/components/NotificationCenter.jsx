import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import { Link } from "react-router-dom";

const NotificationContext = createContext(null);
const API_URL = import.meta.env.VITE_API_URL || window.location.origin;

export function useLatestGenerationNotification() {
  return useContext(NotificationContext).notifications[0]?.id;
}

export function NotificationProvider({ children, enabled, token }) {
  const [notifications, setNotifications] = useState([]);
  const [connectionError, setConnectionError] = useState("");

  useEffect(() => {
    if (!enabled) {
      setNotifications([]);
      setConnectionError("");
      return undefined;
    }

    let active = true;
    let socket;
    let retryTimer;

    async function connect() {
      try {
        const accessToken = typeof token === "function" ? await token() : token;
        if (!active) return;
        const socketUrl = `${API_URL.replace(/^http/, "ws").replace(/\/$/, "")}/api/ws/form-generation?token=${encodeURIComponent(accessToken)}`;
        socket = new WebSocket(socketUrl);
      } catch (error) {
        if (active) {
          setConnectionError(error.message);
          retryTimer = setTimeout(() => { void connect(); }, 2000);
        }
        return;
      }

      socket.onopen = () => setConnectionError("");
      socket.onmessage = (event) => {
        let message;
        try {
          message = JSON.parse(event.data);
        } catch {
          setConnectionError("Received an invalid notification from the server.");
          return;
        }

        if (message.type !== "job_update" || message.job?.status !== "completed") return;
        const forms = Array.isArray(message.forms)
          ? message.forms
          : message.form
            ? [message.form]
            : [];
        if (!forms.length) return;

        const receivedAt = new Date().toISOString();
        setNotifications((current) => {
          const knownFormIds = new Set(current.map((item) => item.formId));
          const additions = forms
            .filter((form) => form?.id && form?.title && !knownFormIds.has(form.id))
            .map((form) => ({
              id: `${message.job.id}:${form.id}`,
              jobId: message.job.id,
              formId: form.id,
              title: form.title,
              receivedAt,
              read: false,
            }));
          return [...additions, ...current].slice(0, 50);
        });
      };
      socket.onerror = () => socket.close();
      socket.onclose = () => {
        if (active) retryTimer = setTimeout(() => { void connect(); }, 2000);
      };
    }

    void connect();
    return () => {
      active = false;
      clearTimeout(retryTimer);
      socket?.close();
    };
  }, [enabled, token]);

  const markRead = useCallback((notificationId) => {
    setNotifications((current) => current.map((item) => (
      item.id === notificationId ? { ...item, read: true } : item
    )));
  }, []);

  const markAllRead = useCallback(() => {
    setNotifications((current) => current.map((item) => ({ ...item, read: true })));
  }, []);

  return (
    <NotificationContext.Provider
      value={{ notifications, connectionError, markRead, markAllRead }}
    >
      {children}
    </NotificationContext.Provider>
  );
}

export default function NotificationCenter() {
  const { notifications, connectionError, markRead, markAllRead } = useContext(NotificationContext);
  const [open, setOpen] = useState(false);
  const unreadCount = notifications.filter((item) => !item.read).length;
  const latestJobId = notifications[0]?.jobId;
  const latestTitles = notifications
    .filter((item) => item.jobId === latestJobId)
    .map((item) => item.title)
    .join(", ");

  return (
    <div className="notification-center">
      <span className="visually-hidden" role="status">{latestTitles && `Ready for approval. ${latestTitles}.`}</span>
      <button
        className="icon-button notification-button"
        type="button"
        aria-label={`Notifications${unreadCount ? ` (${unreadCount} unread)` : ""}`}
        aria-expanded={open}
        aria-controls="notification-menu"
        onClick={() => setOpen((current) => !current)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" />
          <path d="M10 21h4" />
        </svg>
        {unreadCount > 0 && <span className="notification-count">{unreadCount > 9 ? "9+" : unreadCount}</span>}
      </button>
      {open && (
        <section className="notification-menu" id="notification-menu" aria-label="Notifications">
          <div className="notification-menu-heading">
            <strong>Notifications</strong>
            {unreadCount > 0 && (
              <button type="button" className="inline-button" onClick={markAllRead}>
                Mark all read
              </button>
            )}
          </div>
          {connectionError && <p className="notification-error" role="alert">{connectionError}</p>}
          {notifications.length ? (
            <ul className="notification-list">
              {notifications.map((notification) => (
                <li key={notification.id}>
                  <Link
                    className={`notification-item${notification.read ? "" : " unread"}`}
                    to={`/approvals/${notification.formId}`}
                    onClick={() => {
                      markRead(notification.id);
                      setOpen(false);
                    }}
                  >
                    <span className="notification-item-dot" aria-hidden="true" />
                    <span className="notification-item-copy">
                      <strong>Form ready for approval</strong>
                      <span>{notification.title}</span>
                      <small>{new Date(notification.receivedAt).toLocaleString()}</small>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : !connectionError ? (
            <p className="notification-empty">Generated forms awaiting review will appear here.</p>
          ) : null}
        </section>
      )}
    </div>
  );
}
