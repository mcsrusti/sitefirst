import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OBJLoader } from "three/addons/loaders/OBJLoader.js";
import { api, apiJson, formatStamp, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader, statusTone } from "../components/ui";

export default function Viewer3D() {
  const { siteId, toast } = useApp();
  const mountRef = useRef(null);
  const cameraRef = useRef(null);
  const controlsRef = useRef(null);
  const [siteMap, setSiteMap] = useState(null);
  const [pins, setPins] = useState([]);
  const [hazards, setHazards] = useState([]);
  const [label, setLabel] = useState("Inspection pin");
  const [notes, setNotes] = useState("");
  const [coords, setCoords] = useState({ x: 0, y: 0.5, z: 0 });
  const [pickMode, setPickMode] = useState(false);
  const pickModeRef = useRef(false);
  pickModeRef.current = pickMode;

  useEffect(() => {
    if (!siteId) return;
    api(`/api/sites/${siteId}/map`).then((data) => setSiteMap(data.map)).catch((error) => toast(error.message, "error"));
    api(`/api/sites/${siteId}/pins?space=model3d`).then((data) => setPins(data.pins)).catch(() => setPins([]));
    api(`/api/hazards?site_id=${siteId}`).then((data) => setHazards(data.hazards)).catch(() => setHazards([]));
  }, [siteId, toast]);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount || !siteMap?.model_url) return undefined;
    const width = mount.clientWidth || 640;
    const height = 500;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#0B1F3A");
    const camera = new THREE.PerspectiveCamera(50, width / height, 0.1, 1000);
    camera.position.set(4, 3, 6);
    cameraRef.current = camera;

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    mount.innerHTML = "";
    mount.appendChild(renderer.domElement);

    scene.add(new THREE.AmbientLight(0xffffff, 0.75));
    const key = new THREE.DirectionalLight(0xffffff, 1);
    key.position.set(5, 8, 4);
    scene.add(key);
    scene.add(new THREE.GridHelper(10, 10, "#1F8A70", "#1C3A63"));

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controlsRef.current = controls;

    const group = new THREE.Group();
    scene.add(group);
    const url = siteMap.model_url;
    const modelName = (siteMap.model_name || "").toLowerCase();
    const done = (object) => {
      const box = new THREE.Box3().setFromObject(object);
      const size = box.getSize(new THREE.Vector3());
      const max = Math.max(size.x, size.y, size.z) || 1;
      object.scale.setScalar(4 / max);
      box.setFromObject(object);
      const center = box.getCenter(new THREE.Vector3());
      object.position.sub(center);
      group.add(object);
    };
    if (modelName.endsWith(".obj")) {
      new OBJLoader().load(url, done, undefined, (error) => toast(String(error?.message || error), "error"));
    } else {
      new GLTFLoader().load(url, (gltf) => done(gltf.scene), undefined, (error) => toast(String(error?.message || error), "error"));
    }

    pins.forEach((pin) => {
      const mesh = new THREE.Mesh(
        new THREE.SphereGeometry(0.1, 16, 16),
        new THREE.MeshStandardMaterial({ color: "#2AAB8B", emissive: "#0B1F3A" })
      );
      mesh.position.set(pin.x || 0, pin.y || 0, pin.z || 0);
      scene.add(mesh);
    });

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const handleClick = (event) => {
      if (!pickModeRef.current) return;
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(group.children, true);
      if (hits.length > 0) {
        const pt = hits[0].point;
        setCoords({
          x: Number(pt.x.toFixed(2)),
          y: Number(pt.y.toFixed(2)),
          z: Number(pt.z.toFixed(2)),
        });
        setPickMode(false);
        toast("3D coordinates captured from model surface.", "success");
      }
    };
    renderer.domElement.addEventListener("click", handleClick);

    const observer = new ResizeObserver(() => {
      const nextWidth = mount.clientWidth || 640;
      camera.aspect = nextWidth / height;
      camera.updateProjectionMatrix();
      renderer.setSize(nextWidth, height);
    });
    observer.observe(mount);

    let frame = 0;
    const tick = () => {
      controls.update();
      renderer.render(scene, camera);
      frame = requestAnimationFrame(tick);
    };
    tick();
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      renderer.domElement.removeEventListener("click", handleClick);
      controls.dispose();
      renderer.dispose();
      mount.innerHTML = "";
    };
  }, [siteMap, pins, toast]);

  async function upload(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    try {
      const data = await api(`/api/sites/${siteId}/model`, { method: "POST", body });
      setSiteMap(data.map);
      toast("3D model uploaded.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function addPin(event) {
    event.preventDefault();
    try {
      await apiJson(`/api/sites/${siteId}/pins`, "POST", {
        label,
        notes,
        pin_type: "inspection",
        x: Number(coords.x),
        y: Number(coords.y),
        z: Number(coords.z),
        space: "model3d",
      });
      const data = await api(`/api/sites/${siteId}/pins?space=model3d`);
      setPins(data.pins);
      setNotes("");
      toast("Pin added.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function deletePin(pinId) {
    try {
      await api(`/api/pins/${pinId}`, { method: "DELETE" });
      setPins((current) => current.filter((p) => p.id !== pinId));
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function resetCamera() {
    if (cameraRef.current && controlsRef.current) {
      cameraRef.current.position.set(4, 3, 6);
      controlsRef.current.target.set(0, 0, 0);
      controlsRef.current.update();
    }
  }

  return (
    <div>
      <PageHeader
        title="3D Visualization"
        subtitle="Load a prepared GLB, GLTF or OBJ model, including meshes exported from OpenDroneMap. SITEFIRST does not reconstruct a model from video."
      />
      {!siteMap?.model_url ? (
        <EmptyState
          title="No 3D model for this site"
          body="Upload a GLB, GLTF or OBJ model exported from OpenDroneMap or another photogrammetry tool. Ordinary drone video is not faked as a 3D reconstruction."
          action={
            <label className="btn-primary cursor-pointer">
              Upload 3D model
              <input className="hidden" type="file" accept=".glb,.gltf,.obj" onChange={upload} />
            </label>
          }
        />
      ) : (
        <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
          <div>
            <div ref={mountRef} className="overflow-hidden rounded-2xl bg-navy-900" />
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
              <span>Drag to rotate · Scroll to zoom · Right-drag to pan</span>
              <div className="flex gap-2">
                <button type="button" className="btn-ghost py-1 text-xs" onClick={resetCamera}>
                  Reset camera
                </button>
                <button
                  type="button"
                  className={`btn-ghost py-1 text-xs ${pickMode ? "ring-2 ring-mint-500" : ""}`}
                  onClick={() => setPickMode((v) => !v)}
                >
                  {pickMode ? "Click model surface…" : "Pick pin point on model"}
                </button>
              </div>
            </div>
          </div>
          <aside className="space-y-4">
            <section className="card p-4">
              <p className="truncate text-sm font-semibold">{siteMap.model_name}</p>
              <div className="mt-2 flex gap-2">
                <label className="btn-ghost cursor-pointer">
                  Replace
                  <input className="hidden" type="file" accept=".glb,.gltf,.obj" onChange={upload} />
                </label>
                <button
                  className="btn-danger"
                  onClick={() =>
                    api(`/api/sites/${siteId}/model`, { method: "DELETE" }).then(() => setSiteMap({ ...siteMap, model_url: null }))
                  }
                >
                  Remove
                </button>
              </div>
              <form className="mt-4 space-y-2" onSubmit={addPin}>
                <input className="field" placeholder="Pin label" value={label} onChange={(e) => setLabel(e.target.value)} required />
                <textarea
                  className="field"
                  rows={2}
                  placeholder="Hazard or location details"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                />
                <div className="grid grid-cols-3 gap-2">
                  {["x", "y", "z"].map((axis) => (
                    <input
                      key={axis}
                      className="field"
                      type="number"
                      step="0.1"
                      title={axis.toUpperCase()}
                      value={coords[axis]}
                      onChange={(e) => setCoords({ ...coords, [axis]: e.target.value })}
                    />
                  ))}
                </div>
                <button className="btn-primary w-full" type="submit">
                  Add inspection pin
                </button>
              </form>
              <ul className="mt-3 space-y-2 text-sm">
                {pins.map((pin) => (
                  <li key={pin.id} className="flex items-start justify-between gap-2 rounded-xl bg-slate-50 p-2">
                    <div>
                      <div className="font-medium">{pin.label}</div>
                      <div className="text-xs text-slate-500">
                        {pin.notes || "No notes"} · ({pin.x}, {pin.y}, {pin.z})
                      </div>
                    </div>
                    <button className="text-xs text-rose-700" onClick={() => deletePin(pin.id)}>
                      Delete
                    </button>
                  </li>
                ))}
              </ul>
            </section>
            <section className="card p-4">
              <h2 className="font-semibold">Site hazard events</h2>
              <ul className="mt-2 max-h-48 space-y-1.5 overflow-y-auto text-xs">
                {hazards.map((h) => (
                  <li key={h.id} className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-2 py-1.5">
                    <span>
                      {titleCase(h.event_type)} · #{h.track_id ?? "—"} @ {formatStamp(h.timestamp)}
                    </span>
                    <Badge tone={statusTone(h.status)}>{h.status}</Badge>
                  </li>
                ))}
                {!hazards.length && <li className="text-slate-500">No hazards logged for this site.</li>}
              </ul>
            </section>
          </aside>
        </div>
      )}
    </div>
  );
}
