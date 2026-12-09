import React, { createContext, useContext, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useLanguage } from "./i18n.jsx";

const ImportNotificationContext = createContext(null);
const API_URL = import.meta.env.VITE_API_URL || window.location.origin;

export function ImportNotificationProvider({ children, enabled, token }) {
  const [notifications, setNotifications] = useState([]);
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    let socket;
    let timer;

    function retry() {
      if (active) timer = setTimeout(connect, 3000);
    }

    async function connect() {
      try {
        const accessToken = await token();
        if (!active) return;
        const url = new URL(API_URL.replace(/\/$/, "") + "/api/ws/form-generation");
        url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
        socket = new WebSocket(url);
        socket.onopen = () => socket.send(accessToken);
        socket.onclose = retry;
        socket.onerror = () => socket.close();
        socket.onmessage = ({ data }) => {
          if (!active) return;
          let message;
          try {
            message = JSON.parse(data);
          } catch {
            return;
          }
          if (message?.type !== "generation_completed" || !Array.isArray(message.forms)) return;
          const forms = message.forms.filter((form) => form?.id && form?.title);
          if (!forms.length) return;
          setNotifications((current) => [
            ...forms.map((form) => ({ ...form, jobId: message.job_id })),
            ...current,
          ].slice(0, 50));
          setUnread((count) => count + forms.length);
        };
      } catch {
        retry();
      }
    }

    void connect();
    return () => {
      active = false;
      clearTimeout(timer);
      socket?.close();
    };
  }, [enabled, token]);

  return <ImportNotificationContext.Provider value={{ notifications, unread, setUnread }}>
    {children}
  </ImportNotificationContext.Provider>;
}

export function useLatestImport() {
  return useContext(ImportNotificationContext).notifications[0]?.jobId;
}

export default function ImportNotifications() {
  const { t } = useLanguage();
  const { notifications, unread, setUnread } = useContext(ImportNotificationContext);
  const latestJob = notifications[0]?.jobId;
  const titles = notifications.filter((form) => form.jobId === latestJob).map((form) => form.title);
  return <div className="import-notifications">
    <details onToggle={(event) => {
    if (event.currentTarget.open) setUnread(0);
  }}>
    <summary className="button button-outline">
      {t("Notifications")}{unread > 0 && ` (${unread > 99 ? "99+" : unread})`}
    </summary>
    <ul className="import-notification-list">
      {notifications.length === 0 && <li>{t("No import notifications yet.")}</li>}
      {notifications.map((form) => <li key={form.id}>
        <Link className="text-button" to={`/templates/${form.id}`} onClick={(event) => {
          event.currentTarget.closest("details").open = false;
          setUnread(0);
        }}>{form.title}</Link>
      </li>)}
    </ul>
    </details>
    <span className="import-notification-status" role="status">{titles.length > 0 && t("Ready for review. {forms}", { forms: titles.join(", ") })}</span>
  </div>;
}
