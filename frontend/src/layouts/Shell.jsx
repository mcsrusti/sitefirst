import { NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  Bell,
  Box,
  Building2,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  FileBarChart,
  FileText,
  Film,
  GitCompare,
  History,
  LayoutDashboard,
  LogOut,
  Map,
  Menu,
  QrCode,
  Route,
  ScanLine,
  ScanSearch,
  Settings,
  ShieldCheck,
  Timer,
  User,
  UserCheck,
  Users,
  Video,
  X,
} from "lucide-react";
import { useState } from "react";
import { useApp } from "../context/AppState";
import { titleCase } from "../services/api";

function navForRole(role) {
  if (role === "admin") {
    return [
      { to: "/", label: "Admin Dashboard", icon: LayoutDashboard, end: true },
      { to: "/admin/users", label: "Users & Roles", icon: Users },
      { to: "/team", label: "Sites & Teams", icon: Building2 },
      { to: "/footage", label: "Drone Footage", icon: Film },
      { to: "/analysis", label: "AI Video Analysis", icon: ScanSearch },
      { to: "/tracking", label: "Object Tracking", icon: Video },
      { to: "/map", label: "Site Map", icon: Map },
      { to: "/surveys", label: "Survey Compare", icon: GitCompare },
      { to: "/routes", label: "Route Planner", icon: Route },
      { to: "/viewer", label: "3D Visualization", icon: Box },
      { to: "/inspections", label: "Inspections", icon: ClipboardCheck },
      { to: "/hazards", label: "Hazard Review", icon: AlertTriangle },
      { to: "/ground", label: "Ground Verification", icon: ShieldCheck },
      { to: "/qr-management", label: "QR Entry Management", icon: QrCode },
      { to: "/attendance", label: "Live Attendance", icon: UserCheck },
      { to: "/timeline", label: "Activity Timeline", icon: Timer },
      { to: "/audit-logs", label: "Audit Logs", icon: FileText },
      { to: "/reports", label: "Reports", icon: FileBarChart },
      { to: "/notifications", label: "Notifications", icon: Bell },
      { to: "/profile", label: "Profile", icon: User },
      { to: "/settings", label: "Settings", icon: Settings },
    ];
  }
  if (role === "supervisor") {
    return [
      { to: "/", label: "Supervisor Dashboard", icon: LayoutDashboard, end: true },
      { to: "/team", label: "My Sites & Team", icon: Building2 },
      { to: "/footage", label: "Drone Footage", icon: Film },
      { to: "/analysis", label: "AI Video Analysis", icon: ScanSearch },
      { to: "/tracking", label: "Object Tracking", icon: Video },
      { to: "/map", label: "Site Map", icon: Map },
      { to: "/surveys", label: "Survey Compare", icon: GitCompare },
      { to: "/routes", label: "Route Planner", icon: Route },
      { to: "/viewer", label: "3D Visualization", icon: Box },
      { to: "/inspections", label: "Inspections", icon: ClipboardCheck },
      { to: "/hazards", label: "Hazard Review", icon: AlertTriangle },
      { to: "/ground", label: "Ground Verification", icon: ShieldCheck },
      { to: "/qr-management", label: "QR Entry Management", icon: QrCode },
      { to: "/attendance", label: "Live Attendance", icon: UserCheck },
      { to: "/timeline", label: "Activity Timeline", icon: Timer },
      { to: "/reports", label: "Reports", icon: FileBarChart },
      { to: "/notifications", label: "Notifications", icon: Bell },
      { to: "/profile", label: "Profile", icon: User },
      { to: "/settings", label: "Settings", icon: Settings },
    ];
  }
  if (role === "safety_officer") {
    return [
      { to: "/", label: "Safety Dashboard", icon: LayoutDashboard, end: true },
      { to: "/sites", label: "Assigned Sites", icon: Building2 },
      { to: "/hazards", label: "Hazard Verification", icon: AlertTriangle },
      { to: "/analysis", label: "AI Video Review", icon: ScanSearch },
      { to: "/map", label: "Site Map & Zones", icon: Map },
      { to: "/routes", label: "Route Safety", icon: Route },
      { to: "/inspections", label: "Inspections", icon: ClipboardCheck },
      { to: "/ground", label: "Ground Verification", icon: ShieldCheck },
      { to: "/attendance", label: "Live Attendance", icon: UserCheck },
      { to: "/timeline", label: "Activity Timeline", icon: Timer },
      { to: "/reports", label: "Reports", icon: FileBarChart },
      { to: "/notifications", label: "Notifications", icon: Bell },
      { to: "/profile", label: "Profile", icon: User },
    ];
  }
  if (role === "project_manager") {
    return [
      { to: "/", label: "Manager Dashboard", icon: LayoutDashboard, end: true },
      { to: "/sites", label: "Project Sites", icon: Building2 },
      { to: "/routes", label: "Approved Routes", icon: Route },
      { to: "/inspections", label: "Inspections", icon: ClipboardCheck },
      { to: "/attendance", label: "Site Attendance", icon: UserCheck },
      { to: "/timeline", label: "Activity Timeline", icon: Timer },
      { to: "/reports", label: "Reports & Exports", icon: FileBarChart },
      { to: "/notifications", label: "Notifications", icon: Bell },
      { to: "/profile", label: "Profile", icon: User },
    ];
  }
  // WORKER
  return [
    { to: "/", label: "Worker Home", icon: LayoutDashboard, end: true },
    { to: "/worker/scan", label: "Scan Entry / Exit QR", icon: ScanLine },
    { to: "/worker/attendance", label: "My Attendance", icon: History },
    { to: "/ground", label: "My Ground Tasks", icon: ShieldCheck },
    { to: "/worker/routes", label: "Approved Routes & Map", icon: Route },
    { to: "/worker/report-hazard", label: "Report Hazard", icon: AlertTriangle },
    { to: "/notifications", label: "Notifications", icon: Bell },
    { to: "/profile", label: "Profile", icon: User },
  ];
}

export default function Shell() {
  const { user, logout, unreadNotifications, sites, siteId, setSiteId, videos, videoId, setVideoId, toasts, dismissToast } = useApp();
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

  const navItems = navForRole(user?.role);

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

        {!collapsed && user && (
          <div className="border-b border-white/10 px-4 py-3 text-xs">
            <div className="truncate font-semibold text-white">{user.full_name}</div>
            <div className="mt-0.5 text-mint-400">{titleCase(user.role)} · {user.worker_code}</div>
          </div>
        )}

        <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
          {navItems.map((item) => {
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
                <span className={`flex-1 ${collapsed ? "lg:hidden" : ""}`}>{item.label}</span>
                {item.to === "/notifications" && unreadNotifications > 0 && !collapsed && (
                  <span className="rounded-full bg-rose-600 px-2 py-0.5 text-[10px] font-bold text-white">
                    {unreadNotifications}
                  </span>
                )}
              </NavLink>
            );
          })}
        </nav>
      </aside>
      {open && <button className="fixed inset-0 z-30 bg-navy-950/40 lg:hidden" onClick={() => setOpen(false)} aria-label="Close overlay" />}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white/95 px-4 py-3 backdrop-blur">
          <div className="flex flex-wrap items-center gap-3">
            <button className="btn-ghost lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu">
              <Menu size={16} />
            </button>
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">Active site</div>
              <select className="field mt-0.5 max-w-[210px]" value={siteId || ""} onChange={(e) => setSiteId(e.target.value)}>
                {!sites.length && <option value="">No assigned sites</option>}
                {sites.map((site) => (
                  <option key={site.id} value={site.id}>
                    {site.name}
                  </option>
                ))}
              </select>
            </div>
            {user?.role !== "worker" && videos.length > 0 && (
              <div className="hidden sm:block">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">Active footage</div>
                <select className="field mt-0.5 max-w-[230px]" value={videoId || ""} onChange={(e) => setVideoId(e.target.value)}>
                  {videos.map((video) => (
                    <option key={video.id} value={video.id}>
                      {video.original_name} ({video.status})
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => navigate("/notifications")}
              className="btn-ghost relative px-2.5 py-2"
              title="Notifications"
            >
              <Bell size={16} />
              {unreadNotifications > 0 && (
                <span className="absolute -right-1 -top-1 rounded-full bg-rose-600 px-1.5 text-[10px] font-bold text-white">
                  {unreadNotifications}
                </span>
              )}
            </button>
            <button type="button" className="btn-ghost hidden sm:inline-flex" onClick={() => navigate("/profile")}>
              <User size={15} />
              <span>{user?.full_name}</span>
            </button>
            <button
              type="button"
              className="btn-ghost text-rose-700 hover:border-rose-300 hover:text-rose-800"
              onClick={async () => {
                await logout();
                navigate("/login");
              }}
              title="Logout"
            >
              <LogOut size={15} />
              <span className="hidden sm:inline">Logout</span>
            </button>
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
