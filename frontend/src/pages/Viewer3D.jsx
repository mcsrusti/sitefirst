import { useCallback, useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OBJLoader } from "three/addons/loaders/OBJLoader.js";
import { api, apiJson, formatStamp, titleCase } from "../services/api";
import { useApp } from "../context/AppState";
import { Badge, EmptyState, PageHeader, statusTone } from "../components/ui";

const PIPELINE_STAGES = [
  {
    id: "sfm",
    step: "Step 4",
    name: "Structure from Motion (SfM)",
    short: "Sparse point cloud",
    detail:
      "Estimates camera positions, orientations, image relations, and matched 3D features to build an initial sparse point cloud (X: horizontal, Y: ground direction, Z: height).",
  },
  {
    id: "mvs",
    step: "Step 5",
    name: "Multi-View Stereo (MVS)",
    short: "Dense point cloud",
    detail: "Uses multi-image correspondences to estimate additional surface detail and generate a dense point cloud.",
  },
  {
    id: "mesh",
    step: "Step 6",
    name: "Mesh generation",
    short: "3D triangle mesh",
    detail: "Connects neighbouring surface points with triangular surfaces to form the visible 3D shape.",
  },
  {
    id: "texture",
    step: "Step 7",
    name: "Texture mapping",
    short: "Textured 3D model",
    detail: "Applies colours and visual details from the original photographs onto the 3D mesh.",
  },
];

function buildPointsObject(pointsData, pointSize = 0.055) {
  const positions = new Float32Array(pointsData.length * 3);
  const colors = new Float32Array(pointsData.length * 3);
  for (let i = 0; i < pointsData.length; i += 1) {
    const [x, y, z, r = 42, g = 171, b = 139] = pointsData[i];
    positions[i * 3] = x;
    positions[i * 3 + 1] = y;
    positions[i * 3 + 2] = z;
    colors[i * 3] = r / 255;
    colors[i * 3 + 1] = g / 255;
    colors[i * 3 + 2] = b / 255;
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  const material = new THREE.PointsMaterial({ size: pointSize, vertexColors: true, sizeAttenuation: true });
  return new THREE.Points(geometry, material);
}

function buildMeshGeometry(meshData) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(meshData.positions || [], 3));
  if (meshData.uvs?.length) {
    geometry.setAttribute("uv", new THREE.Float32BufferAttribute(meshData.uvs, 2));
  }
  if (meshData.colors?.length) {
    geometry.setAttribute("color", new THREE.Float32BufferAttribute(meshData.colors, 3));
  }
  if (meshData.indices?.length) {
    geometry.setIndex(meshData.indices);
  }
  geometry.computeVertexNormals();
  return geometry;
}

export default function Viewer3D() {
  const { siteId, videos, videoId, toast } = useApp();
  const mountRef = useRef(null);
  const cameraRef = useRef(null);
  const controlsRef = useRef(null);
  const [viewTab, setViewTab] = useState("3d");
  const [siteMap, setSiteMap] = useState(null);
  const [recon, setRecon] = useState(null);
  const [ortho, setOrtho] = useState(null);
  const [drapeOrtho, setDrapeOrtho] = useState(false);
  const [stage, setStage] = useState("texture");
  const [reconstructing, setReconstructing] = useState(false);
  const [stitching, setStitching] = useState(false);
  const [selectedVideoId, setSelectedVideoId] = useState("");
  const [odmMeshFile, setOdmMeshFile] = useState(null);
  const [odmOrthoFile, setOdmOrthoFile] = useState(null);
  const [importingOdm, setImportingOdm] = useState(false);
  const [pins, setPins] = useState([]);
  const [hazards, setHazards] = useState([]);
  const [label, setLabel] = useState("Inspection pin");
  const [notes, setNotes] = useState("");
  const [coords, setCoords] = useState({ x: 0, y: 0.5, z: 0 });
  const [pickMode, setPickMode] = useState(false);
  const pickModeRef = useRef(false);
  pickModeRef.current = pickMode;

  const loadAll = useCallback(async () => {
    if (!siteId) return;
    const [mapRes, reconRes, orthoRes, pinRes, hazRes] = await Promise.all([
      api(`/api/sites/${siteId}/map`),
      api(`/api/sites/${siteId}/reconstruction`).catch(() => ({ reconstruction: null })),
      api(`/api/sites/${siteId}/orthomosaic`).catch(() => ({ orthomosaic: null })),
      api(`/api/sites/${siteId}/pins?space=model3d`).catch(() => ({ pins: [] })),
      api(`/api/hazards?site_id=${siteId}`).catch(() => ({ hazards: [] })),
    ]);
    setSiteMap(mapRes.map);
    setRecon(reconRes.reconstruction || null);
    setOrtho(orthoRes.orthomosaic || null);
    setPins(pinRes.pins || []);
    setHazards(hazRes.hazards || []);
  }, [siteId]);

  useEffect(() => {
    loadAll().catch((error) => toast(error.message, "error"));
  }, [loadAll, toast]);

  useEffect(() => {
    if (videoId) setSelectedVideoId(String(videoId));
    else if (videos.length) setSelectedVideoId(String(videos[0].id));
  }, [videoId, videos]);

  useEffect(() => {
    const mount = mountRef.current;
    if (viewTab !== "3d" || !mount || (!siteMap?.model_url && !recon)) return undefined;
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

    scene.add(new THREE.AmbientLight(0xffffff, 0.85));
    const key = new THREE.DirectionalLight(0xffffff, 1);
    key.position.set(5, 8, 4);
    scene.add(key);
    scene.add(new THREE.GridHelper(10, 10, "#1F8A70", "#1C3A63"));
    scene.add(new THREE.AxesHelper(2.2));

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controlsRef.current = controls;

    const group = new THREE.Group();
    scene.add(group);

    const orthoTextureUrl = drapeOrtho && ortho?.url ? ortho.url : null;

    if (recon) {
      if (stage === "sfm") {
        if (recon.sparse_points?.length) {
          group.add(buildPointsObject(recon.sparse_points, 0.08));
        }
        (recon.cameras || []).forEach((cam) => {
          const pos = new THREE.Vector3(...(cam.position || [0, 0, 0]));
          const dir = new THREE.Vector3(...(cam.forward || [0, 0, 1])).normalize();
          const cone = new THREE.Mesh(
            new THREE.ConeGeometry(0.11, 0.24, 4),
            new THREE.MeshStandardMaterial({ color: "#F59E0B", emissive: "#78350F" })
          );
          cone.position.copy(pos);
          cone.lookAt(pos.clone().add(dir));
          cone.rotateX(Math.PI / 2);
          group.add(cone);
          group.add(new THREE.ArrowHelper(dir, pos, 0.55, 0xfbbf24, 0.14, 0.08));
        });
      } else if (stage === "mvs") {
        if (recon.dense_points?.length) {
          group.add(buildPointsObject(recon.dense_points, 0.045));
        }
      } else if (stage === "mesh") {
        const geom = buildMeshGeometry(recon.mesh || {});
        if (geom.getIndex() && geom.getIndex().count > 0) {
          const solid = new THREE.Mesh(
            geom,
            new THREE.MeshStandardMaterial({
              color: "#94A3B8",
              roughness: 0.75,
              metalness: 0.1,
              side: THREE.DoubleSide,
              flatShading: true,
            })
          );
          const wire = new THREE.Mesh(
            geom,
            new THREE.MeshBasicMaterial({ color: "#2AAB8B", wireframe: true, transparent: true, opacity: 0.55 })
          );
          group.add(solid);
          group.add(wire);
        } else if (recon.dense_points?.length) {
          group.add(buildPointsObject(recon.dense_points, 0.045));
        }
      } else {
        const geom = buildMeshGeometry(recon.mesh || {});
        const texUrl = orthoTextureUrl || recon.steps?.texture?.texture_url;
        if (geom.getIndex() && geom.getIndex().count > 0 && texUrl) {
          const sep = texUrl.includes("?") ? "&" : "?";
          const texture = new THREE.TextureLoader().load(`${texUrl}${sep}v=${encodeURIComponent(siteMap?.updated_at || "1")}`);
          texture.colorSpace = THREE.SRGBColorSpace;
          const mesh = new THREE.Mesh(
            geom,
            new THREE.MeshStandardMaterial({
              map: texture,
              roughness: 0.85,
              side: THREE.DoubleSide,
            })
          );
          group.add(mesh);
        } else if (geom.getIndex() && geom.getIndex().count > 0) {
          group.add(
            new THREE.Mesh(
              geom,
              new THREE.MeshStandardMaterial({ vertexColors: true, side: THREE.DoubleSide })
            )
          );
        } else if (recon.dense_points?.length) {
          group.add(buildPointsObject(recon.dense_points, 0.05));
        }
      }
    } else if (siteMap?.model_url) {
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

        if (stage === "sfm" || stage === "mvs") {
          const stride = stage === "sfm" ? 4 : 1;
          const sampled = [];
          object.traverse((child) => {
            if (child.isMesh && child.geometry?.attributes?.position) {
              child.updateWorldMatrix(true, false);
              const posAttr = child.geometry.attributes.position;
              const colAttr = child.geometry.attributes.color;
              const v = new THREE.Vector3();
              for (let i = 0; i < posAttr.count; i += stride) {
                v.fromBufferAttribute(posAttr, i).applyMatrix4(child.matrixWorld);
                const r = colAttr ? Math.round(colAttr.getX(i) * 255) : 42;
                const g = colAttr ? Math.round(colAttr.getY(i) * 255) : 171;
                const b = colAttr ? Math.round(colAttr.getZ(i) * 255) : 139;
                sampled.push([v.x, v.y, v.z, r, g, b]);
              }
            }
          });
          if (sampled.length) {
            group.add(buildPointsObject(sampled, stage === "sfm" ? 0.09 : 0.045));
            return;
          }
        } else if (stage === "mesh") {
          object.traverse((child) => {
            if (child.isMesh) {
              child.material = new THREE.MeshBasicMaterial({
                color: "#2AAB8B",
                wireframe: true,
              });
            }
          });
        } else if (orthoTextureUrl) {
          const texture = new THREE.TextureLoader().load(orthoTextureUrl);
          texture.colorSpace = THREE.SRGBColorSpace;
          if (!modelName.endsWith(".obj")) texture.flipY = false;
          object.traverse((child) => {
            if (child.isMesh) {
              child.material = new THREE.MeshStandardMaterial({
                map: texture,
                roughness: 0.9,
                side: THREE.DoubleSide,
              });
            }
          });
        }
        group.add(object);
      };
      if (modelName.endsWith(".obj")) {
        new OBJLoader().load(url, done, undefined, (error) => toast(String(error?.message || error), "error"));
      } else {
        new GLTFLoader().load(url, (gltf) => done(gltf.scene), undefined, (error) => toast(String(error?.message || error), "error"));
      }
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
  }, [viewTab, siteMap, recon, ortho, drapeOrtho, stage, pins, toast]);

  async function upload(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    try {
      const data = await api(`/api/sites/${siteId}/model`, { method: "POST", body });
      setSiteMap(data.map);
      setRecon(null);
      setStage("texture");
      setViewTab("3d");
      toast("3D model uploaded.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function reconstructFromPhotos(event) {
    const files = Array.from(event.target.files || []);
    event.target.value = "";
    if (files.length < 2) {
      return toast("Select at least 2 overlapping photos for SfM + MVS reconstruction.", "error");
    }
    const body = new FormData();
    files.forEach((f) => body.append("files", f));
    setReconstructing(true);
    try {
      const data = await api(`/api/sites/${siteId}/reconstruct`, { method: "POST", body });
      setSiteMap(data.map);
      setRecon(data.reconstruction);
      await loadAll();
      setStage("texture");
      setViewTab("3d");
      toast("3D reconstruction & orthomosaic completed (SfM → MVS → Mesh → Texture).", "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setReconstructing(false);
    }
  }

  async function reconstructFromVideo() {
    if (!selectedVideoId) {
      return toast("Select an uploaded drone video first.", "error");
    }
    setReconstructing(true);
    try {
      const data = await apiJson(`/api/sites/${siteId}/reconstruct`, "POST", {
        video_id: Number(selectedVideoId),
        num_frames: 5,
      });
      setSiteMap(data.map);
      setRecon(data.reconstruction);
      await loadAll();
      setStage("texture");
      setViewTab("3d");
      toast("3D reconstruction & orthomosaic from video keyframes completed.", "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setReconstructing(false);
    }
  }

  async function stitchOrthomosaicPhotos(event) {
    const files = Array.from(event.target.files || []);
    event.target.value = "";
    if (files.length < 2) return toast("Select at least 2 overlapping drone photos to stitch.", "error");
    const body = new FormData();
    files.forEach((f) => body.append("files", f));
    setStitching(true);
    try {
      const data = await api(`/api/sites/${siteId}/orthomosaic`, { method: "POST", body });
      setOrtho(data.orthomosaic);
      setViewTab("orthomosaic");
      toast("Orthomosaic stitched from drone photos.", "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setStitching(false);
    }
  }

  async function stitchOrthomosaicVideo() {
    if (!selectedVideoId) return toast("Select a drone video first.", "error");
    setStitching(true);
    try {
      const data = await apiJson(`/api/sites/${siteId}/orthomosaic`, "POST", {
        video_id: Number(selectedVideoId),
        num_frames: 5,
      });
      setOrtho(data.orthomosaic);
      setViewTab("orthomosaic");
      toast("Orthomosaic stitched from video keyframes.", "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setStitching(false);
    }
  }

  async function uploadOrthomosaicFile(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    setStitching(true);
    try {
      const data = await api(`/api/sites/${siteId}/orthomosaic`, { method: "POST", body });
      setOrtho(data.orthomosaic);
      setViewTab("orthomosaic");
      toast("Orthomosaic uploaded.", "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setStitching(false);
    }
  }

  async function applyOrthoToSiteMap() {
    try {
      const data = await apiJson(`/api/sites/${siteId}/orthomosaic/apply-to-map`, "POST", {});
      setSiteMap(data.map);
      toast("Orthomosaic applied as active Site Map & Survey version.", "success");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function importOdmOutputs(event) {
    event.preventDefault();
    if (!odmMeshFile && !odmOrthoFile) {
      return toast("Select an OpenDroneMap 3D mesh (.glb/.gltf/.obj) and/or orthophoto (.tif/.png/.jpg).", "error");
    }
    const body = new FormData();
    if (odmMeshFile) body.append("mesh", odmMeshFile);
    if (odmOrthoFile) body.append("orthophoto", odmOrthoFile);
    setImportingOdm(true);
    try {
      const data = await api(`/api/sites/${siteId}/odm-import`, { method: "POST", body });
      setSiteMap(data.map);
      if (data.orthomosaic) setOrtho(data.orthomosaic);
      setRecon(null);
      setOdmMeshFile(null);
      setOdmOrthoFile(null);
      event.target.reset();
      setStage("texture");
      setViewTab(data.map?.model_url ? "3d" : "orthomosaic");
      toast("OpenDroneMap outputs imported.", "success");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      setImportingOdm(false);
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

  const hasModel = Boolean(siteMap?.model_url || recon);
  const activeStageMeta = PIPELINE_STAGES.find((s) => s.id === stage) || PIPELINE_STAGES[3];
  const odmCmd =
    "docker run -ti --rm -v C:/path/to/drone_photos:/datasets/code/images opendronemap/odm --project-path /datasets --gltf";

  return (
    <div>
      <PageHeader
        title="3D Visualization, Orthomosaic & OpenDroneMap"
        subtitle="Reconstruct 3D site models (SfM → MVS → Mesh → Texture), stitch or view 2D Orthomosaics, and import OpenDroneMap (ODM) meshes & orthophotos."
        actions={
          <div className="flex flex-wrap gap-2">
            {[
              ["3d", "3D Model & Stages"],
              ["orthomosaic", `Orthomosaic${ortho ? " ✓" : ""}`],
              ["odm", "OpenDroneMap (ODM)"],
            ].map(([id, lbl]) => (
              <button
                key={id}
                type="button"
                onClick={() => setViewTab(id)}
                className={viewTab === id ? "btn-navy" : "btn-ghost"}
              >
                {lbl}
              </button>
            ))}
          </div>
        }
      />

      {viewTab === "3d" && (
        <>
          <section className="card mb-4 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-navy-900">Photogrammetry pipeline (Steps 4–7)</h2>
                <p className="text-xs text-slate-500">
                  Generate a sparse point cloud (SfM), dense point cloud (MVS), triangle mesh, and textured 3D model, or upload an external mesh.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className={`btn-primary cursor-pointer ${reconstructing ? "opacity-60 pointer-events-none" : ""}`}>
                  {reconstructing ? "Reconstructing…" : "Reconstruct from photos (2+)"}
                  <input className="hidden" type="file" accept="image/*" multiple onChange={reconstructFromPhotos} />
                </label>
                {videos.length > 0 && (
                  <div className="flex items-center gap-1.5">
                    <select
                      className="field max-w-[200px] py-1.5 text-xs"
                      value={selectedVideoId}
                      onChange={(e) => setSelectedVideoId(e.target.value)}
                    >
                      {videos.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.original_name}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="btn-navy py-1.5 text-xs"
                      disabled={reconstructing}
                      onClick={reconstructFromVideo}
                    >
                      Reconstruct from video
                    </button>
                  </div>
                )}
                <label className="btn-ghost cursor-pointer">
                  Upload GLB / GLTF / OBJ
                  <input className="hidden" type="file" accept=".glb,.gltf,.obj" onChange={upload} />
                </label>
              </div>
            </div>

            <div className="mt-3 grid gap-2 md:grid-cols-4">
              {PIPELINE_STAGES.map((item) => {
                const active = stage === item.id;
                const stepStats = recon?.steps?.[item.id];
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setStage(item.id)}
                    className={`rounded-xl border p-3 text-left transition ${
                      active ? "border-mint-500 bg-mint-100/70 ring-1 ring-mint-500" : "border-slate-200 bg-slate-50 hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] font-bold uppercase tracking-wide text-mint-500">{item.step}</span>
                      {stepStats && (
                        <Badge tone="navy">
                          {item.id === "sfm" && `${stepStats.sparse_point_count} pts`}
                          {item.id === "mvs" && `${stepStats.dense_point_count} pts`}
                          {item.id === "mesh" && `${stepStats.triangle_count} tris`}
                          {item.id === "texture" && "Textured"}
                        </Badge>
                      )}
                    </div>
                    <div className="mt-0.5 text-xs font-bold text-navy-900">{item.name}</div>
                    <div className="mt-0.5 text-[11px] text-slate-600">{item.short}</div>
                  </button>
                );
              })}
            </div>
          </section>

          {!hasModel ? (
            <EmptyState
              title="No 3D model for this site"
              body="Upload 2 or more overlapping drone photos above, reconstruct keyframes from a drone video, upload a GLB/GLTF/OBJ mesh, or switch to the OpenDroneMap tab."
            />
          ) : (
            <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
              <div>
                <div ref={mountRef} className="overflow-hidden rounded-2xl bg-navy-900" />
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                  <span>Drag to rotate · Scroll to zoom · Right-drag to pan</span>
                  <div className="flex flex-wrap items-center gap-2">
                    {ortho?.url && (
                      <label className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-navy-900">
                        <input
                          type="checkbox"
                          checked={drapeOrtho}
                          onChange={(e) => {
                            setDrapeOrtho(e.target.checked);
                            if (e.target.checked) setStage("texture");
                          }}
                        />
                        Drape Orthomosaic on 3D model
                      </label>
                    )}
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

                <div className="card mt-3 p-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-navy-900">
                      {activeStageMeta.step}: {activeStageMeta.name}
                    </span>
                    <span className="text-slate-500">
                      Point cloud axes: <strong>X</strong> horizontal · <strong>Y</strong> other ground direction · <strong>Z</strong> height
                    </span>
                  </div>
                  <p className="mt-1 text-slate-600">{activeStageMeta.detail}</p>
                  {recon?.steps && (
                    <div className="mt-2 flex flex-wrap gap-2">
                      <Badge tone="slate">Views: {recon.views_used}</Badge>
                      <Badge tone="slate">Cameras estimated (SfM): {recon.steps.sfm?.camera_count}</Badge>
                      <Badge tone="slate">Matched features: {recon.steps.sfm?.matched_features}</Badge>
                      <Badge tone="slate">Sparse cloud: {recon.steps.sfm?.sparse_point_count} pts</Badge>
                      <Badge tone="slate">Dense cloud (MVS): {recon.steps.mvs?.dense_point_count} pts</Badge>
                      <Badge tone="slate">Mesh triangles: {recon.steps.mesh?.triangle_count}</Badge>
                    </div>
                  )}
                </div>
              </div>
              <aside className="space-y-4">
                <section className="card p-4">
                  <p className="truncate text-sm font-semibold">{siteMap?.model_name || "Reconstructed 3D Model"}</p>
                  <div className="mt-2 flex gap-2">
                    <label className="btn-ghost cursor-pointer">
                      Replace
                      <input className="hidden" type="file" accept=".glb,.gltf,.obj" onChange={upload} />
                    </label>
                    <button
                      className="btn-danger"
                      onClick={() =>
                        api(`/api/sites/${siteId}/model`, { method: "DELETE" }).then(() => {
                          setSiteMap({ ...siteMap, model_url: null });
                          setRecon(null);
                        })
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
        </>
      )}

      {viewTab === "orthomosaic" && (
        <section className="card space-y-4 p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-navy-900">2D Orthomosaic (Top-Down Stitched Aerial Map)</h2>
              <p className="text-xs text-slate-500">
                Stitch overlapping drone photos or video keyframes into a single orthomosaic, or upload an orthophoto generated by OpenDroneMap (PNG, JPG, GeoTIFF).
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label className={`btn-primary cursor-pointer ${stitching ? "opacity-60 pointer-events-none" : ""}`}>
                {stitching ? "Processing…" : "Stitch from photos (2+)"}
                <input className="hidden" type="file" accept="image/*" multiple onChange={stitchOrthomosaicPhotos} />
              </label>
              {videos.length > 0 && (
                <button type="button" className="btn-navy" disabled={stitching} onClick={stitchOrthomosaicVideo}>
                  Stitch from video
                </button>
              )}
              <label className="btn-ghost cursor-pointer">
                Upload Orthomosaic / GeoTIFF
                <input className="hidden" type="file" accept="image/*,.tif,.tiff" onChange={uploadOrthomosaicFile} />
              </label>
            </div>
          </div>

          {!ortho?.url ? (
            <EmptyState
              title="No orthomosaic stored for this site"
              body="Stitch 2+ overlapping drone photos above, stitch keyframes from an uploaded video, or upload an ODM orthophoto (.tif, .png, .jpg)."
            />
          ) : (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="green">{titleCase(ortho.method || "orthomosaic")}</Badge>
                  <span><strong>Resolution:</strong> {ortho.width} × {ortho.height} px</span>
                  <span><strong>Source:</strong> {ortho.source_name || "Orthomosaic"}</span>
                  {ortho.views_stitched > 1 && <span><strong>Views stitched:</strong> {ortho.views_stitched}</span>}
                </div>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className="btn-primary py-1 text-xs" onClick={applyOrthoToSiteMap}>
                    Use as Site Map &amp; Survey
                  </button>
                  <button
                    type="button"
                    className="btn-ghost py-1 text-xs"
                    onClick={() => {
                      setDrapeOrtho(true);
                      setStage("texture");
                      setViewTab("3d");
                    }}
                  >
                    Drape on 3D Model
                  </button>
                  <a className="btn-ghost py-1 text-xs" href={ortho.url} download={`site-${siteId}-orthomosaic.jpg`}>
                    Download JPG
                  </a>
                </div>
              </div>
              <div className="overflow-hidden rounded-2xl border border-slate-200 bg-navy-900 p-2">
                <img
                  src={ortho.url}
                  alt="Site Orthomosaic"
                  className="mx-auto max-h-[560px] w-auto rounded-xl object-contain"
                />
              </div>
            </div>
          )}
        </section>
      )}

      {viewTab === "odm" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <form className="card space-y-3 p-4" onSubmit={importOdmOutputs}>
            <div>
              <h2 className="text-sm font-semibold text-navy-900">Import OpenDroneMap (ODM) Outputs</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Upload the 3D textured mesh and/or orthophoto produced by OpenDroneMap or WebODM to inspect them in SITEFIRST.
              </p>
            </div>
            <div>
              <label className="label">ODM 3D Textured Mesh (.glb, .gltf, .obj)</label>
              <input
                className="field"
                type="file"
                accept=".glb,.gltf,.obj"
                onChange={(e) => setOdmMeshFile(e.target.files?.[0] || null)}
              />
              <p className="mt-1 text-[11px] text-slate-500">
                Typical ODM path: <code>odm_texturing/odm_textured_model_geo.glb</code> or <code>.obj</code>
              </p>
            </div>
            <div>
              <label className="label">ODM Orthophoto (.tif, .tiff, .png, .jpg)</label>
              <input
                className="field"
                type="file"
                accept="image/*,.tif,.tiff"
                onChange={(e) => setOdmOrthoFile(e.target.files?.[0] || null)}
              />
              <p className="mt-1 text-[11px] text-slate-500">
                Typical ODM path: <code>odm_orthophoto/odm_orthophoto.tif</code> (auto-converted for web &amp; 3D draping)
              </p>
            </div>
            <button type="submit" className="btn-primary" disabled={importingOdm}>
              {importingOdm ? "Importing OpenDroneMap files…" : "Import OpenDroneMap Assets"}
            </button>
          </form>

          <section className="card space-y-3 p-4">
            <div>
              <h2 className="text-sm font-semibold text-navy-900">OpenDroneMap (ODM) Local / Docker Workflow</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Run OpenDroneMap locally on high-resolution nadir &amp; oblique drone photo sets, or use SITEFIRST&apos;s built-in Steps 4–7 SfM/MVS/Orthomosaic pipeline on the other tabs.
              </p>
            </div>
            <div className="rounded-xl bg-navy-900 p-3 font-mono text-xs text-mint-100 overflow-x-auto">
              {odmCmd}
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className="btn-ghost text-xs"
                onClick={() => {
                  navigator.clipboard?.writeText(odmCmd);
                  toast("OpenDroneMap Docker command copied.", "success");
                }}
              >
                Copy ODM command
              </button>
              <button type="button" className="btn-navy text-xs" onClick={() => setViewTab("orthomosaic")}>
                Open Orthomosaic tab
              </button>
            </div>
            <ul className="list-disc space-y-1 pl-5 text-xs text-slate-600">
              <li><strong>Step 4 (SfM):</strong> Camera poses + sparse point cloud (<code>opensfm</code> in ODM).</li>
              <li><strong>Step 5 (MVS):</strong> Dense point cloud (<code>odm_georeferencing/odm_georeferenced_model.laz</code>).</li>
              <li><strong>Step 6–7 (Mesh &amp; Texture):</strong> Exported to <code>odm_textured_model_geo.glb</code> / <code>.obj</code>.</li>
              <li><strong>Orthophoto:</strong> Exported to <code>odm_orthophoto.tif</code> for 2D mapping &amp; Route Planner.</li>
            </ul>
          </section>
        </div>
      )}
    </div>
  );
}
