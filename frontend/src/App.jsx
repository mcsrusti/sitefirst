import { Navigate, Route, Routes } from "react-router-dom";
import Shell from "./layouts/Shell";
import Dashboard from "./pages/Dashboard";
import Sites from "./pages/Sites";
import Footage from "./pages/Footage";
import Analysis from "./pages/Analysis";
import Tracking from "./pages/Tracking";
import SiteMapPage from "./pages/SiteMapPage";
import SurveyCompare from "./pages/SurveyCompare";
import RoutePlanner from "./pages/RoutePlanner";
import Viewer3D from "./pages/Viewer3D";
import Inspections from "./pages/Inspections";
import InspectionDetail from "./pages/InspectionDetail";
import Ground from "./pages/Ground";
import Timeline from "./pages/Timeline";
import Reports from "./pages/Reports";
import Settings from "./pages/Settings";

export default function App() {
  return (
    <Routes>
      <Route element={<Shell />}>
        <Route index element={<Dashboard />} />
        <Route path="sites" element={<Sites />} />
        <Route path="footage" element={<Footage />} />
        <Route path="analysis" element={<Analysis />} />
        <Route path="tracking" element={<Tracking />} />
        <Route path="map" element={<SiteMapPage />} />
        <Route path="surveys" element={<SurveyCompare />} />
        <Route path="routes" element={<RoutePlanner />} />
        <Route path="viewer" element={<Viewer3D />} />
        <Route path="inspections" element={<Inspections />} />
        <Route path="inspections/:id" element={<InspectionDetail />} />
        <Route path="ground" element={<Ground />} />
        <Route path="timeline" element={<Timeline />} />
        <Route path="reports" element={<Reports />} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
