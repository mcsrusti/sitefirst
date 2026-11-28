import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, apiJson } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader } from "../components/ui";

export default function Notifications() {
  const { refreshNotifications, toast } = useApp();
  const [items, setItems] = useState([]);
  const navigate = useNavigate();

  const load = useCallback(async () => {
    const data = await api("/api/notifications");
    setItems(data.notifications || []);
    refreshNotifications();
  }, [refreshNotifications]);

  useEffect(() => {
    load().catch((error) => toast(error.message, "error"));
  }, [load, toast]);

  async function markRead(item) {
    if (!item.is_read) {
      await apiJson(`/api/notifications/${item.id}/read`, "POST", {});
      await load();
    }
    if (item.link_path) navigate(item.link_path);
  }

  async function readAll() {
    await apiJson("/api/notifications/read-all", "POST", {});
    await load();
    toast("All notifications marked as read.", "success");
  }

  return (
    <div>
      <PageHeader
        title="Notifications"
        subtitle="Alerts for task assignments, hazard reports, route approvals, site entry restrictions and QR scans."
        actions={
          items.some((i) => !i.is_read) && (
            <button className="btn-ghost" onClick={readAll}>
              Mark all read
            </button>
          )
        }
      />
      {!items.length ? (
        <EmptyState title="No notifications" body="Notifications relevant to your role and assigned sites appear here." />
      ) : (
        <div className="space-y-2">
          {items.map((item) => (
            <button
              key={item.id}
              onClick={() => markRead(item)}
              className={`card block w-full p-3 text-left transition ${item.is_read ? "opacity-75" : "ring-1 ring-mint-500"}`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-semibold text-navy-900">
                  {!item.is_read && <span className="h-2 w-2 rounded-full bg-mint-500" />}
                  {item.title}
                  {item.site_name && <Badge tone="slate">{item.site_name}</Badge>}
                </div>
                <span className="text-xs text-slate-400">{item.created_at}</span>
              </div>
              <p className="mt-1 text-sm text-slate-600">{item.message}</p>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
