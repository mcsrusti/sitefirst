import { useEffect, useState } from "react";
import { MapPin, ShieldCheck, AlertTriangle } from "lucide-react";
import SiteCanvas from "../components/SiteCanvas";
import { Badge, PageHeader, Spinner, titleCase } from "../components/ui";
import { useAppState } from "../context/AppState";
import { api } from "../services/api";

export default function WorkerRoutes() {
  const { sites, activeSiteId, setActiveSiteId } = useAppState();
  const [siteMap, setSiteMap] = useState(null);
  const [zones, setZones] = useState([]);
  const [routes, setRoutes] = useState([]);
  const [markers, setMarkers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  const activeSite = sites.find((s) => s.id === activeSiteId);

  const load = async () => {
    if (!activeSiteId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setErr("");
    try {
      const mRes = await api(`/api/sites/${activeSiteId}/map`);
      setSiteMap(mRes.site_map || null);
      setZones(mRes.zones || []);
      setMarkers(mRes.markers || []);
      if (mRes.site_map?.id) {
        const rRes = await api(`/api/maps/${mRes.site_map.id}/routes`);
        setRoutes(rRes.routes || []);
      } else {
        setRoutes([]);
      }
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [activeSiteId]);

  const approvedRoutes = routes.filter((r) => r.approval_status === "approved");

  return (
    <div className="max-w-4xl mx-auto">
      <PageHeader
        title="Approved Walking Routes & Site Map"
        subtitle="Supervisor-approved safe corridors, restricted areas, and safety instructions for your assigned site."
        actions={
          <select className="field w-56" value={activeSiteId || ""} onChange={(e) => setActiveSiteId(Number(e.target.value))}>
            {sites.map((s) => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
        }
      />

      {err && <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800">{err}</div>}

      {activeSite?.safety_announcements && (
        <div className="mb-4 rounded-xl bg-amber-50 border border-amber-200 p-4 text-sm text-amber-900 flex items-start gap-2.5">
          <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold">Site Safety Announcement</div>
            <div>{activeSite.safety_announcements}</div>
          </div>
        </div>
      )}

      {loading ? (
        <div className="p-8 flex justify-center"><Spinner /></div>
      ) : (
        <div className="space-y-5">
          <div className="card p-4">
            {siteMap ? (
              <SiteCanvas
                imageUrl={siteMap.image_url}
                siteMap={siteMap}
                zones={zones}
                routes={approvedRoutes}
                markers={markers}
                showCorridor
              />
            ) : (
              <div className="py-12 text-center text-slate-500 text-sm">No site map uploaded for this site yet.</div>
            )}
          </div>

          <div className="card p-5">
            <div className="font-semibold text-slate-900 mb-3 flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-mint-700" /> Approved Safe Routes ({approvedRoutes.length})
            </div>
            <div className="space-y-3">
              {approvedRoutes.map((r) => (
                <div key={r.id} className="rounded-xl border border-emerald-200 bg-emerald-50/40 p-4 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="font-semibold text-slate-900 flex items-center gap-2">
                      <MapPin className="w-4 h-4 text-emerald-700" /> {r.name}
                    </div>
                    <div className="text-xs text-slate-600 mt-1">
                      {r.entrance ? `Entrance: ${r.entrance}` : "Approved walkway"} {r.destination ? `→ ${r.destination}` : ""}
                    </div>
                    {r.safety_recommendation && (
                      <div className="text-xs text-navy-800 mt-1">Safety note: {r.safety_recommendation}</div>
                    )}
                  </div>
                  <Badge tone="green">{titleCase(r.approval_status)}</Badge>
                </div>
              ))}
              {!approvedRoutes.length && (
                <div className="text-sm text-slate-500">No supervisor-approved walking routes published yet for this site.</div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
