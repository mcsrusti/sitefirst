import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, apiJson } from "../services/api";

const AppState = createContext(null);
const SITE_KEY = "sitefirst.siteId";
const VIDEO_KEY = "sitefirst.videoId";

export function AppStateProvider({ children }) {
  const [user, setUser] = useState(null);
  const [needsAdminSetup, setNeedsAdminSetup] = useState(false);
  const [authLoading, setAuthLoading] = useState(true);
  const [sites, setSites] = useState([]);
  const [videos, setVideos] = useState([]);
  const [unreadNotifications, setUnreadNotifications] = useState(0);
  const [siteId, setSiteIdState] = useState(() => Number(localStorage.getItem(SITE_KEY)) || null);
  const [videoId, setVideoIdState] = useState(() => Number(localStorage.getItem(VIDEO_KEY)) || null);
  const [toasts, setToasts] = useState([]);
  const [loadingSites, setLoadingSites] = useState(false);

  const toast = useCallback((message, tone = "info") => {
    const id = `${Date.now()}-${Math.random()}`;
    setToasts((current) => [...current, { id, message, tone }]);
    setTimeout(() => {
      setToasts((current) => current.filter((item) => item.id !== id));
    }, 4200);
  }, []);

  const dismissToast = useCallback((id) => {
    setToasts((current) => current.filter((item) => item.id !== id));
  }, []);

  const refreshNotifications = useCallback(async () => {
    if (!user) return;
    try {
      const data = await api("/api/notifications");
      setUnreadNotifications(data.unread_count || 0);
    } catch {
      // ignore transient poll errors
    }
  }, [user]);

  const refreshAuth = useCallback(async () => {
    setAuthLoading(true);
    try {
      const data = await api("/api/auth/status");
      setNeedsAdminSetup(Boolean(data.needs_admin_setup));
      setUser(data.user || null);
      return data;
    } catch {
      setUser(null);
      return null;
    } finally {
      setAuthLoading(false);
    }
  }, []);

  const refreshSites = useCallback(async () => {
    if (!user) {
      setSites([]);
      return [];
    }
    setLoadingSites(true);
    try {
      const data = await api("/api/sites");
      setSites(data.sites);
      setSiteIdState((current) => {
        const exists = data.sites.some((site) => site.id === current);
        const next = exists ? current : data.sites[0]?.id || null;
        if (next) localStorage.setItem(SITE_KEY, String(next));
        else localStorage.removeItem(SITE_KEY);
        return next;
      });
      return data.sites;
    } finally {
      setLoadingSites(false);
    }
  }, [user]);

  const refreshVideos = useCallback(
    async (forSite = siteId) => {
      if (!user || user.role === "worker") {
        setVideos([]);
        return [];
      }
      const query = forSite ? `?site_id=${forSite}` : "";
      const data = await api(`/api/videos${query}`);
      setVideos(data.videos);
      setVideoIdState((current) => {
        const exists = data.videos.some((video) => video.id === current);
        const next = exists ? current : data.videos[0]?.id || null;
        if (next) localStorage.setItem(VIDEO_KEY, String(next));
        else localStorage.removeItem(VIDEO_KEY);
        return next;
      });
      return data.videos;
    },
    [siteId, user]
  );

  useEffect(() => {
    refreshAuth();
  }, [refreshAuth]);

  useEffect(() => {
    if (!user) {
      setSites([]);
      setVideos([]);
      setUnreadNotifications(0);
      return;
    }
    refreshSites().catch((error) => toast(error.message, "error"));
    refreshNotifications();
    const timer = setInterval(refreshNotifications, 20000);
    return () => clearInterval(timer);
  }, [user, refreshSites, refreshNotifications, toast]);

  useEffect(() => {
    if (!user || !siteId || user.role === "worker") {
      setVideos([]);
      return;
    }
    refreshVideos(siteId).catch(() => setVideos([]));
  }, [user, siteId, refreshVideos]);

  const login = useCallback(async (email, password) => {
    const data = await apiJson("/api/auth/login", "POST", { email, password });
    setUser(data.user);
    setNeedsAdminSetup(false);
    return data.user;
  }, []);

  const register = useCallback(async (payload) => {
    const data = await apiJson("/api/auth/register", "POST", payload);
    setUser(data.user);
    return data.user;
  }, []);

  const setupAdmin = useCallback(async (payload) => {
    const data = await apiJson("/api/auth/setup-admin", "POST", payload);
    setUser(data.user);
    setNeedsAdminSetup(false);
    return data.user;
  }, []);

  const logout = useCallback(async () => {
    try {
      await apiJson("/api/auth/logout", "POST", {});
    } catch {
      // ignore
    }
    setUser(null);
    setSites([]);
    setVideos([]);
    setUnreadNotifications(0);
  }, []);

  const setSiteId = (id) => {
    const next = Number(id);
    setSiteIdState(next);
    localStorage.setItem(SITE_KEY, String(next));
  };

  const setVideoId = (id) => {
    const next = id ? Number(id) : null;
    setVideoIdState(next);
    if (next) localStorage.setItem(VIDEO_KEY, String(next));
    else localStorage.removeItem(VIDEO_KEY);
  };

  const value = useMemo(
    () => ({
      user,
      setUser,
      needsAdminSetup,
      authLoading,
      refreshAuth,
      login,
      register,
      setupAdmin,
      logout,
      unreadNotifications,
      refreshNotifications,
      sites,
      videos,
      siteId,
      videoId,
      setSiteId,
      setVideoId,
      refreshSites,
      refreshVideos,
      loadingSites,
      toast,
      toasts,
      dismissToast,
      site: sites.find((item) => item.id === siteId) || null,
      video: videos.find((item) => item.id === videoId) || null,
    }),
    [
      user,
      needsAdminSetup,
      authLoading,
      refreshAuth,
      login,
      register,
      setupAdmin,
      logout,
      unreadNotifications,
      refreshNotifications,
      sites,
      videos,
      siteId,
      videoId,
      refreshSites,
      refreshVideos,
      loadingSites,
      toast,
      toasts,
      dismissToast,
    ]
  );

  return <AppState.Provider value={value}>{children}</AppState.Provider>;
}

export function useApp() {
  const ctx = useContext(AppState);
  if (!ctx) throw new Error("useApp must be used inside AppStateProvider");
  return ctx;
}
