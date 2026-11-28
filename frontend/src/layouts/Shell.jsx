import { NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  Activity,
  Box,
  Building2,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  FileBarChart,
  Film,
  GitCompare,
  LayoutDashboard,
  Map,
  Menu,
  Route,
  ScanSearch,
  Settings,
  ShieldCheck,
  Timer,
  Video,
  X,
} from "lucide-react";
import { useState } from "react";
import { useApp } from "../context/AppState";

const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/sites", label: "My Sites", icon: Building2 },
  { to: "/footage", label: "Drone Footage", icon: Film },
  { to: "/analysis", label: "AI Video Analysis", icon: ScanSearch },
  { to: "/tracking", label: "Object Tracking", icon: Video },
  { to: "/map", label: "Site Map", icon: Map },
  { to: "/surveys", label: "Survey Compare", icon: GitCompare },
  { to: "/routes", label: "Route Planner", icon: Route },
  { to: "/viewer", label: "3D Visualization", icon: Box },
  { to: "/inspections", label: "Inspections", icon: ClipboardCheck },
  { to: "/ground", label: "Ground Verification", icon: ShieldCheck },
  { to: "/timeline", label: "Activity Timeline", icon: Timer },
  { to: "/reports", label: "Reports", icon: FileBarChart },
  { to: "/settings", label: "Settings", icon: Settings },
];

export default function Shell() {
  const { sites, siteId, setSiteId, videos, videoId, setVideoId, toasts, dismissToast } = useApp();
  const [open, setOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("sitefirst.sidebarCollapsed") === "1");
  const navigate = useNavigate();

  function toggleCollapsed() {
    setCollapsed((prev) => {
      const next = !prev;
      localStorage.setItem("sitefirst.sidebarCollapsed", next ? "1" : "0");
      return next;
    });
  }

  return (
    <div className="flex min-h-screen bg-[#f4f7fb]">
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex flex-col bg-navy-900 text-white transition-all duration-200 lg:static lg:translate-x-0 ${
          collapsed ? "lg:w-20" : "lg:w-72"
        } w-72 ${open ? "translate-x-0" : "-translate-x-full"}`}
      >
        <div className="flex items-start justify-between gap-2 border-b border-white/10 px-4 py-5">
          <button className="min-w-0 text-left" onClick={() => navigate("/")} title="SITEFIRST Dashboard">
            <div className="flex items-center gap-2.5">
              <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-mint-500">
                <Activity size={18} />
              </span>
              {!collapsed && (
                <div className="min-w-0">
                  <div className="text-lg font-bold tracking-wide">SITEFIRST</div>
                  <div className="max-w-[175px] text-[11px] leading-snug text-slate-300">
                    Drone-Based Pre-Entry Inspection &amp; Route Planning
                  </div>
                </div>
              )}
            </div>
          </button>
          <button
            className="hidden rounded-lg p-1.5 text-slate-300 hover:bg-white/10 hover:text-white lg:inline-flex"
            onClick={toggleCollapsed}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
          </button>
          <button className="lg:hidden" onClick={() => setOpen(false)} aria-label="Close menu">
            <X size={18} />
          </button>
        </div>
        <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
          {NAV.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                title={item.label}
                onClick={() => setOpen(false)}
                className={({ isActive }) =>
                  `flex items-center ${collapsed ? "lg:justify-center lg:px-2" : ""} gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition ${
                    isActive ? "bg-mint-500/20 text-white ring-1 ring-mint-400/40" : "text-slate-300 hover:bg-white/5 hover:text-white"
                  }`
                }
              >
                <Icon size={17} className="shrink-0" />
                <span className={collapsed ? "lg:hidden" : ""}>{item.label}</span>
              </NavLink>
            );
          })}
        </nav>
      </aside>
      {open && <button className="fixed inset-0 z-30 bg-navy-950/40 lg:hidden" onClick={() => setOpen(false)} aria-label="Close overlay" />}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white/95 px-4 py-3 backdrop-blur">
          <div className="flex items-center gap-3">
            <button className="btn-ghost lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu">
              <Menu size={16} />
            </button>
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">Active site</div>
              <select className="field mt-0.5 max-w-[220px]" value={siteId || ""} onChange={(e) => setSiteId(e.target.value)}>
                {sites.map((site) => (
                  <option key={site.id} value={site.id}>
                    {site.name}
                  </option>
                ))}
              </select>
            </div>
            {videos.length > 0 && (
              <div className="hidden sm:block">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">Active footage</div>
                <select className="field mt-0.5 max-w-[240px]" value={videoId || ""} onChange={(e) => setVideoId(e.target.value)}>
                  {videos.map((video) => (
                    <option key={video.id} value={video.id}>
                      {video.original_name} ({video.status})
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
          <div className="hidden text-xs text-slate-500 md:block">
            AI output is decision support only · Supervisor verification required
          </div>
        </header>
        <main className="flex-1 px-4 py-5 lg:px-8">
          <Outlet />
        </main>
      </div>

      <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2">
        {toasts.map((item) => (
          <button
            key={item.id}
            onClick={() => dismissToast(item.id)}
            className={`pointer-events-auto rounded-xl px-4 py-3 text-left text-sm font-medium text-white shadow-lg ${
              item.tone === "error" ? "bg-rose-700" : item.tone === "success" ? "bg-mint-500" : "bg-navy-900"
            }`}
          >
            {item.message}
          </button>
        ))}
      </div>
    </div>
  );
}
