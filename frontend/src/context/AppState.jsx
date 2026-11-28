import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api } from "../services/api";

const AppState = createContext(null);
const SITE_KEY = "sitefirst.siteId";
const VIDEO_KEY = "sitefirst.videoId";

export function AppStateProvider({ children }) {
  const [sites, setSites] = useState([]);
  const [videos, setVideos] = useState([]);
  const [siteId, setSiteIdState] = useState(() => Number(localStorage.getItem(SITE_KEY)) || null);
  const [videoId, setVideoIdState] = useState(() => Number(localStorage.getItem(VIDEO_KEY)) || null);
  const [toasts, setToasts] = useState([]);
  const [loadingSites, setLoadingSites] = useState(true);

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

  const refreshSites = useCallback(async () => {
    const data = await api("/api/sites");
    setSites(data.sites);
    setSiteIdState((current) => {
      const exists = data.sites.some((site) => site.id === current);
      const next = exists ? current : data.sites[0]?.id || null;
      if (next) localStorage.setItem(SITE_KEY, String(next));
      return next;
    });
    return data.sites;
  }, []);

  const refreshVideos = useCallback(async (forSite = siteId) => {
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
  }, [siteId]);

  useEffect(() => {
    refreshSites()
      .catch((error) => toast(error.message, "error"))
      .finally(() => setLoadingSites(false));
  }, [refreshSites, toast]);

  useEffect(() => {
    if (!siteId) return;
    refreshVideos(siteId).catch((error) => toast(error.message, "error"));
  }, [siteId, refreshVideos, toast]);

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
    [sites, videos, siteId, videoId, refreshSites, refreshVideos, loadingSites, toast, toasts, dismissToast]
  );

  return <AppState.Provider value={value}>{children}</AppState.Provider>;
}

export function useApp() {
  const ctx = useContext(AppState);
  if (!ctx) throw new Error("useApp must be used inside AppStateProvider");
  return ctx;
}
