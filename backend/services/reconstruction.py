"""Photogrammetry reconstruction pipeline (Steps 4-7: SfM, MVS, Mesh, Texture).

Builds a real multi-view 3D reconstruction from overlapping photographs or
sampled drone video frames using OpenCV SIFT feature matching, Essential-matrix
pose recovery, triangulation, dense optical-flow multi-view stereo, Delaunay
triangulation meshing, and photograph texture mapping.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np


def _resize_max(image: np.ndarray, max_dim: int = 720) -> np.ndarray:
    h, w = image.shape[:2]
    scale = min(1.0, max_dim / max(h, w))
    if scale >= 0.999:
        return image
    return cv2.resize(image, (max(16, int(round(w * scale))), max(16, int(round(h * scale)))), interpolation=cv2.INTER_AREA)


def _camera_intrinsics(width: int, height: int) -> np.ndarray:
    f = 0.9 * max(width, height)
    return np.array(
        [
            [f, 0.0, width / 2.0],
            [0.0, f, height / 2.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def _to_viewer_coords(pt_cam: np.ndarray) -> tuple[float, float, float]:
    """Map camera-frame (x right, y down, z forward) to Three.js (X right, Y height/up, Z ground)."""
    return float(pt_cam[0]), float(-pt_cam[1]), float(pt_cam[2])


def _to_survey_coords(viewer_pt: np.ndarray) -> list[float]:
    """Map viewer (x, y_up, z_ground) to surveying X (horizontal), Y (ground), Z (height)."""
    return [round(float(viewer_pt[0]), 4), round(float(viewer_pt[2]), 4), round(float(viewer_pt[1]), 4)]


def extract_video_keyframes(video_path: Path, out_dir: Path, num_frames: int = 5) -> list[Path]:
    """Sample evenly spaced frames from a drone video for multi-view reconstruction."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError("Could not open the selected video file.")
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total < 2:
            raise ValueError("Video must have at least 2 frames.")
        count = max(2, min(num_frames, total))
        # Focus on the middle 80% if long, or full span if short.
        start_idx = int(total * 0.05) if total > 20 else 0
        end_idx = int(total * 0.95) if total > 20 else total - 1
        indices = sorted({int(round(v)) for v in np.linspace(start_idx, max(start_idx + 1, end_idx), count)})
        out_dir.mkdir(parents=True, exist_ok=True)
        saved: list[Path] = []
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            target = out_dir / f"frame_{idx:05d}.jpg"
            cv2.imwrite(str(target), frame)
            saved.append(target)
        if len(saved) < 2:
            raise ValueError("Could not extract at least 2 frames from the video.")
        return saved
    finally:
        cap.release()


def _filter_triangulated(pts_4d: np.ndarray, R1: np.ndarray, t1: np.ndarray, R2: np.ndarray, t2: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    w = pts_4d[3]
    valid_w = np.abs(w) > 1e-6
    pts_3d = np.zeros((pts_4d.shape[1], 3), dtype=np.float64)
    pts_3d[valid_w] = (pts_4d[:3, valid_w] / w[valid_w]).T

    cam1_z = (R1[2:3, :] @ pts_3d.T + t1[2:3, :]).ravel()
    cam2_z = (R2[2:3, :] @ pts_3d.T + t2[2:3, :]).ravel()
    norms = np.linalg.norm(pts_3d, axis=1)
    mask = valid_w & (cam1_z > 0.05) & (cam2_z > 0.05) & np.isfinite(norms) & (norms < 1e4)
    if np.count_nonzero(mask) < 4:
        return pts_3d[mask], mask
    med = np.median(norms[mask])
    if med > 0:
        mask = mask & (norms <= max(med * 4.5, 5.0))
    return pts_3d[mask], mask


def reconstruct_from_images(
    image_paths: list[Path],
    out_dir: Path,
    site_id: int,
    source_label: str = "photos",
) -> dict:
    """Run Steps 4-7 (SfM -> MVS -> Mesh -> Texture) and persist artifacts in out_dir."""
    if len(image_paths) < 2:
        raise ValueError("At least 2 overlapping photographs are required for 3D reconstruction.")

    images_bgr: list[np.ndarray] = []
    images_gray: list[np.ndarray] = []
    names: list[str] = []
    for path in image_paths[:10]:
        img = cv2.imread(str(path))
        if img is None:
            continue
        img = _resize_max(img, 720)
        images_bgr.append(img)
        images_gray.append(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        names.append(path.name)

    if len(images_bgr) < 2:
        raise ValueError("Could not read at least 2 valid image files.")

    # Ensure uniform size with the primary image for intrinsics & dense stereo.
    h0, w0 = images_bgr[0].shape[:2]
    for idx in range(1, len(images_bgr)):
        if images_bgr[idx].shape[:2] != (h0, w0):
            images_bgr[idx] = cv2.resize(images_bgr[idx], (w0, h0), interpolation=cv2.INTER_AREA)
            images_gray[idx] = cv2.cvtColor(images_bgr[idx], cv2.COLOR_BGR2GRAY)

    K = _camera_intrinsics(w0, h0)
    sift = cv2.SIFT_create(nfeatures=1600)
    matcher = cv2.BFMatcher(cv2.NORM_L2)

    features = [sift.detectAndCompute(gray, None) for gray in images_gray]

    # Step 4 — Structure from Motion (SfM)
    poses_R = [np.eye(3, dtype=np.float64)]
    poses_t = [np.zeros((3, 1), dtype=np.float64)]
    sparse_raw: list[np.ndarray] = []
    sparse_rgb: list[list[int]] = []
    total_matched_features = 0
    best_pair = None
    best_pair_inliers = 0

    for i in range(len(images_bgr) - 1):
        kp1, des1 = features[i]
        kp2, des2 = features[i + 1]
        if des1 is None or des2 is None or len(kp1) < 12 or len(kp2) < 12:
            # Chain previous pose if a single frame is weak
            poses_R.append(poses_R[-1].copy())
            poses_t.append(poses_t[-1].copy())
            continue

        raw_matches = matcher.knnMatch(des1, des2, k=2)
        good = []
        for pair in raw_matches:
            if len(pair) == 2 and pair[0].distance < 0.78 * pair[1].distance:
                good.append(pair[0])
        total_matched_features += len(good)

        if len(good) < 10:
            poses_R.append(poses_R[-1].copy())
            poses_t.append(poses_t[-1].copy())
            continue

        pts1 = np.float64([kp1[m.queryIdx].pt for m in good])
        pts2 = np.float64([kp2[m.trainIdx].pt for m in good])

        E, emask = cv2.findEssentialMat(pts1, pts2, K, method=cv2.RANSAC, prob=0.999, threshold=2.5)
        if E is None or E.shape != (3, 3):
            poses_R.append(poses_R[-1].copy())
            poses_t.append(poses_t[-1].copy())
            continue

        inliers, R_rel, t_rel, pose_mask = cv2.recoverPose(E, pts1, pts2, K, mask=emask)
        if inliers < 8:
            poses_R.append(poses_R[-1].copy())
            poses_t.append(poses_t[-1].copy())
            continue

        R_prev = poses_R[-1]
        t_prev = poses_t[-1]
        R_next = R_rel @ R_prev
        t_next = R_rel @ t_prev + t_rel
        poses_R.append(R_next)
        poses_t.append(t_next)

        inlier_idx = np.where(pose_mask.ravel() > 0)[0]
        if len(inlier_idx) == 0:
            continue
        p1_in = pts1[inlier_idx]
        p2_in = pts2[inlier_idx]
        P1 = K @ np.hstack([R_prev, t_prev])
        P2 = K @ np.hstack([R_next, t_next])
        pts_4d = cv2.triangulatePoints(P1, P2, p1_in.T, p2_in.T)
        pts_3d, valid_mask = _filter_triangulated(pts_4d, R_prev, t_prev, R_next, t_next)

        if len(pts_3d) > best_pair_inliers:
            best_pair_inliers = len(pts_3d)
            best_pair = (i, i + 1, R_prev, t_prev, R_next, t_next)

        valid_u = p1_in[valid_mask]
        img_i = images_bgr[i]
        for pt3, (u, v) in zip(pts_3d, valid_u):
            xi = min(w0 - 1, max(0, int(round(u))))
            yi = min(h0 - 1, max(0, int(round(v))))
            b, g, r = img_i[yi, xi]
            sparse_raw.append(pt3)
            sparse_rgb.append([int(r), int(g), int(b)])

    if best_pair is None or len(sparse_raw) < 6:
        raise ValueError(
            f"Structure from Motion found {total_matched_features} feature matches and {len(sparse_raw)} triangulated points, "
            "which is not enough for 3D reconstruction. Provide overlapping multi-angle site photos or a drone video with camera movement."
        )

    # Step 5 — Multi-View Stereo (MVS) dense point cloud on the strongest stereo pair
    ref_i, ref_j, R1, t1, R2, t2 = best_pair
    flow = cv2.calcOpticalFlowFarneback(
        images_gray[ref_i],
        images_gray[ref_j],
        None,
        pyr_scale=0.5,
        levels=3,
        winsize=15,
        iterations=3,
        poly_n=5,
        poly_sigma=1.2,
        flags=0,
    )
    step = max(4, min(w0, h0) // 90)
    margin = max(8, step)
    ys = np.arange(margin, h0 - margin, step)
    xs = np.arange(margin, w0 - margin, step)
    grid_x, grid_y = np.meshgrid(xs, ys)
    u1 = grid_x.ravel().astype(np.float64)
    v1 = grid_y.ravel().astype(np.float64)
    du = flow[grid_y.ravel(), grid_x.ravel(), 0]
    dv = flow[grid_y.ravel(), grid_x.ravel(), 1]
    disp = np.hypot(du, dv)
    max_disp = 0.30 * max(w0, h0)
    flow_ok = (disp > 0.25) & (disp < max_disp)

    dense_raw: np.ndarray
    dense_uv: np.ndarray
    dense_rgb: list[list[int]] = []
    if np.count_nonzero(flow_ok) >= 20:
        p1_dense = np.column_stack([u1[flow_ok], v1[flow_ok]])
        p2_dense = np.column_stack([u1[flow_ok] + du[flow_ok], v1[flow_ok] + dv[flow_ok]])
        P1 = K @ np.hstack([R1, t1])
        P2 = K @ np.hstack([R2, t2])
        dense_4d = cv2.triangulatePoints(P1, P2, p1_dense.T, p2_dense.T)
        dense_3d, valid_dense = _filter_triangulated(dense_4d, R1, t1, R2, t2)
        dense_raw = dense_3d
        dense_uv = p1_dense[valid_dense]
    else:
        dense_raw = np.array(sparse_raw, dtype=np.float64)
        dense_uv = np.zeros((len(dense_raw), 2), dtype=np.float64)

    if len(dense_raw) < 20:
        # Fallback: augment with sparse points if optical-flow baseline was tiny
        dense_raw = np.array(sparse_raw, dtype=np.float64)
        dense_uv = np.zeros((len(dense_raw), 2), dtype=np.float64)

    ref_img = images_bgr[ref_i]
    for u, v in dense_uv:
        xi = min(w0 - 1, max(0, int(round(u))))
        yi = min(h0 - 1, max(0, int(round(v))))
        b, g, r = ref_img[yi, xi]
        dense_rgb.append([int(r), int(g), int(b)])

    # Normalize all geometry into a centered ~4-unit Three.js frame
    sparse_arr = np.array(sparse_raw, dtype=np.float64)
    sparse_viewer = np.array([_to_viewer_coords(p) for p in sparse_arr], dtype=np.float64)
    dense_viewer = np.array([_to_viewer_coords(p) for p in dense_raw], dtype=np.float64)

    # Clamp dense outliers relative to sparse cloud extent
    sp_med = np.median(sparse_viewer, axis=0)
    sp_span = max(float(np.percentile(np.linalg.norm(sparse_viewer - sp_med, axis=1), 90)), 1e-3)
    keep_dense = np.linalg.norm(dense_viewer - sp_med, axis=1) <= sp_span * 2.5
    if np.count_nonzero(keep_dense) >= 20:
        dense_viewer = dense_viewer[keep_dense]
        dense_uv = dense_uv[keep_dense]
        dense_rgb = [dense_rgb[k] for k in np.where(keep_dense)[0]]

    center = np.median(dense_viewer if len(dense_viewer) >= 20 else sparse_viewer, axis=0)
    all_pts = dense_viewer - center
    extent = max(float(np.percentile(np.linalg.norm(all_pts, axis=1), 95)), 1e-3)
    scale = 2.2 / extent

    sparse_norm = (sparse_viewer - center) * scale
    dense_norm = (dense_viewer - center) * scale

    cam_entries = []
    for idx, (R_c, t_c) in enumerate(zip(poses_R, poses_t)):
        c_cam = (-R_c.T @ t_c).ravel()
        c_view = (np.array(_to_viewer_coords(c_cam)) - center) * scale
        fwd_cam = R_c.T @ np.array([0.0, 0.0, 1.0])
        fwd_view = np.array(_to_viewer_coords(fwd_cam))
        norm_f = float(np.linalg.norm(fwd_view)) or 1.0
        fwd_unit = (fwd_view / norm_f).tolist()
        cam_entries.append(
            {
                "label": names[idx] if idx < len(names) else f"View {idx + 1}",
                "position": [round(float(v), 4) for v in c_view],
                "survey_position": _to_survey_coords(c_view),
                "forward": [round(float(v), 4) for v in fwd_unit],
            }
        )

    # Step 6 — Mesh generation via Delaunay triangulation in reference (u, v) plane
    mesh_indices: list[int] = []
    mesh_vertices = dense_norm
    mesh_uvs = np.column_stack([dense_uv[:, 0] / max(w0, 1), 1.0 - dense_uv[:, 1] / max(h0, 1)]) if len(dense_uv) else np.zeros((len(mesh_vertices), 2))

    if len(dense_uv) >= 6 and np.any(dense_uv > 0):
        subdiv = cv2.Subdiv2D((0, 0, int(w0) + 1, int(h0) + 1))
        uv_to_idx: dict[tuple[int, int], int] = {}
        for idx, (u, v) in enumerate(dense_uv):
            key = (int(round(u)), int(round(v)))
            if key in uv_to_idx:
                continue
            if 0 <= u < w0 and 0 <= v < h0:
                subdiv.insert((float(u), float(v)))
                uv_to_idx[key] = idx
        triangles = subdiv.getTriangleList()
        raw_tris: list[tuple[int, int, int, float]] = []
        edge_lengths: list[float] = []
        for tri in triangles:
            p0 = (int(round(tri[0])), int(round(tri[1])))
            p1 = (int(round(tri[2])), int(round(tri[3])))
            p2 = (int(round(tri[4])), int(round(tri[5])))
            i0 = uv_to_idx.get(p0)
            i1 = uv_to_idx.get(p1)
            i2 = uv_to_idx.get(p2)
            if i0 is None or i1 is None or i2 is None or len({i0, i1, i2}) < 3:
                continue
            v0, v1, v2 = mesh_vertices[i0], mesh_vertices[i1], mesh_vertices[i2]
            e0 = float(np.linalg.norm(v1 - v0))
            e1 = float(np.linalg.norm(v2 - v1))
            e2 = float(np.linalg.norm(v0 - v2))
            max_e = max(e0, e1, e2)
            raw_tris.append((i0, i1, i2, max_e))
            edge_lengths.append(max_e)
        if edge_lengths:
            max_allowed = max(float(np.median(edge_lengths)) * 3.8, 0.25)
            for i0, i1, i2, max_e in raw_tris:
                if max_e <= max_allowed:
                    mesh_indices.extend([i0, i1, i2])

    # Step 7 — Texture mapping (.obj + .mtl + texture.jpg)
    out_dir.mkdir(parents=True, exist_ok=True)
    tex_path = out_dir / "texture.jpg"
    mtl_path = out_dir / "model.mtl"
    obj_path = out_dir / "model.obj"
    stages_path = out_dir / "stages.json"

    cv2.imwrite(str(tex_path), ref_img)
    mtl_path.write_text(
        "newmtl site_texture\n"
        "Ka 0.25 0.25 0.25\n"
        "Kd 1.00 1.00 1.00\n"
        "Ks 0.05 0.05 0.05\n"
        f"map_Kd /api/sites/{site_id}/reconstruction/texture\n",
        encoding="utf-8",
    )

    obj_lines = [
        "# SITEFIRST Photogrammetry Reconstruction (SfM -> MVS -> Mesh -> Texture)",
        "mtllib model.mtl",
        "usemtl site_texture",
    ]
    for (vx, vy, vz), (r, g, b) in zip(mesh_vertices, dense_rgb):
        obj_lines.append(f"v {vx:.5f} {vy:.5f} {vz:.5f} {r / 255.0:.4f} {g / 255.0:.4f} {b / 255.0:.4f}")
    for u_t, v_t in mesh_uvs:
        obj_lines.append(f"vt {u_t:.5f} {v_t:.5f}")
    for k in range(0, len(mesh_indices), 3):
        a = mesh_indices[k] + 1
        b = mesh_indices[k + 1] + 1
        c = mesh_indices[k + 2] + 1
        obj_lines.append(f"f {a}/{a} {b}/{b} {c}/{c}")
    obj_path.write_text("\n".join(obj_lines) + "\n", encoding="utf-8")

    # Cap dense preview list for fast JSON serialization while keeping full count
    max_preview_pts = 8000
    stride = max(1, len(dense_norm) // max_preview_pts)
    dense_payload = [
        [round(float(p[0]), 4), round(float(p[1]), 4), round(float(p[2]), 4), c[0], c[1], c[2]]
        for p, c in zip(dense_norm[::stride], dense_rgb[::stride])
    ]
    sparse_payload = [
        [round(float(p[0]), 4), round(float(p[1]), 4), round(float(p[2]), 4), c[0], c[1], c[2]]
        for p, c in zip(sparse_norm, sparse_rgb)
    ]

    mesh_positions = [round(float(v), 4) for pt in mesh_vertices for v in pt]
    mesh_uvs_flat = [round(float(v), 4) for uv in mesh_uvs for v in uv]
    mesh_colors_flat = [round(c / 255.0, 4) for rgb in dense_rgb for c in rgb]

    stages = {
        "source_label": source_label,
        "views_used": len(images_bgr),
        "view_names": names,
        "reference_view": names[ref_i] if ref_i < len(names) else "View 1",
        "axes": {
            "X": "Horizontal position",
            "Y": "Other ground direction",
            "Z": "Height",
        },
        "steps": {
            "sfm": {
                "title": "Step 4 — Structure from Motion (SfM)",
                "camera_count": len(cam_entries),
                "matched_features": int(total_matched_features),
                "sparse_point_count": len(sparse_payload),
            },
            "mvs": {
                "title": "Step 5 — Multi-View Stereo (MVS)",
                "dense_point_count": int(len(dense_norm)),
            },
            "mesh": {
                "title": "Step 6 — Mesh generation",
                "vertex_count": int(len(mesh_vertices)),
                "triangle_count": int(len(mesh_indices) // 3),
            },
            "texture": {
                "title": "Step 7 — Texture mapping",
                "texture_url": f"/api/sites/{site_id}/reconstruction/texture",
                "obj_url": f"/api/sites/{site_id}/model",
                "textured": True,
            },
        },
        "cameras": cam_entries,
        "sparse_points": sparse_payload,
        "dense_points": dense_payload,
        "mesh": {
            "positions": mesh_positions,
            "uvs": mesh_uvs_flat,
            "colors": mesh_colors_flat,
            "indices": mesh_indices,
        },
    }
    stages_path.write_text(json.dumps(stages), encoding="utf-8")

    # Also build an orthomosaic preview if possible
    ortho_path = out_dir / "orthomosaic.jpg"
    ortho_info = None
    try:
        ortho_info = build_orthomosaic(image_paths[:8], ortho_path)
    except Exception:
        # Fallback to primary reference view if views have pure forward motion unsuitable for planar mosaic
        cv2.imwrite(str(ortho_path), ref_img)
        ortho_info = {
            "path": str(ortho_path),
            "width": int(ref_img.shape[1]),
            "height": int(ref_img.shape[0]),
            "views_stitched": 1,
            "method": "reference_nadir",
        }
    stages["orthomosaic"] = {
        "url": f"/api/sites/{site_id}/orthomosaic/image",
        "width": ortho_info["width"],
        "height": ortho_info["height"],
        "views_stitched": ortho_info["views_stitched"],
        "method": ortho_info["method"],
    }
    stages_path.write_text(json.dumps(stages), encoding="utf-8")
    return {
        "obj_path": str(obj_path),
        "stages_path": str(stages_path),
        "stages": stages,
    }


def _stitch_via_homography(images_bgr: list[np.ndarray]) -> np.ndarray | None:
    """Fallback planar orthomosaic stitcher using SIFT + RANSAC homographies."""
    if len(images_bgr) < 2:
        return images_bgr[0] if images_bgr else None
    sift = cv2.SIFT_create(nfeatures=1200)
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    ref_idx = len(images_bgr) // 2
    H_to_ref: dict[int, np.ndarray] = {ref_idx: np.eye(3, dtype=np.float64)}

    def pair_homography(src_img: np.ndarray, dst_img: np.ndarray) -> np.ndarray | None:
        g1 = cv2.cvtColor(src_img, cv2.COLOR_BGR2GRAY)
        g2 = cv2.cvtColor(dst_img, cv2.COLOR_BGR2GRAY)
        kp1, des1 = sift.detectAndCompute(g1, None)
        kp2, des2 = sift.detectAndCompute(g2, None)
        if des1 is None or des2 is None or len(kp1) < 10 or len(kp2) < 10:
            return None
        matches = matcher.knnMatch(des1, des2, k=2)
        good = [m[0] for m in matches if len(m) == 2 and m[0].distance < 0.78 * m[1].distance]
        if len(good) < 8:
            return None
        p1 = np.float32([kp1[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
        p2 = np.float32([kp2[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
        H, _ = cv2.findHomography(p1, p2, cv2.RANSAC, 5.0)
        return H

    for i in range(ref_idx - 1, -1, -1):
        H = pair_homography(images_bgr[i], images_bgr[i + 1])
        if H is not None:
            H_to_ref[i] = H_to_ref[i + 1] @ H
    for i in range(ref_idx + 1, len(images_bgr)):
        H = pair_homography(images_bgr[i], images_bgr[i - 1])
        if H is not None:
            H_to_ref[i] = H_to_ref[i - 1] @ H

    if len(H_to_ref) < 2:
        return None

    corners_all = []
    for idx, H in H_to_ref.items():
        h, w = images_bgr[idx].shape[:2]
        c = np.float32([[0, 0], [w, 0], [w, h], [0, h]]).reshape(-1, 1, 2)
        warped_c = cv2.perspectiveTransform(c, H).reshape(-1, 2)
        corners_all.append(warped_c)
    all_pts = np.vstack(corners_all)
    min_x, min_y = np.floor(all_pts.min(axis=0)).astype(int)
    max_x, max_y = np.ceil(all_pts.max(axis=0)).astype(int)

    # Guard against wildly distorted homographies
    ref_h, ref_w = images_bgr[ref_idx].shape[:2]
    out_w = max(1, min(int(max_x - min_x), ref_w * 4))
    out_h = max(1, min(int(max_y - min_y), ref_h * 4))
    if out_w > ref_w * 3.8 or out_h > ref_h * 3.8:
        return None

    T = np.array([[1.0, 0.0, float(-min_x)], [0.0, 1.0, float(-min_y)], [0.0, 0.0, 1.0]], dtype=np.float64)
    canvas = np.zeros((out_h, out_w, 3), dtype=np.uint8)
    for idx, H in H_to_ref.items():
        warped = cv2.warpPerspective(images_bgr[idx], T @ H, (out_w, out_h))
        mask = np.any(warped > 0, axis=2)
        empty = ~np.any(canvas > 0, axis=2)
        canvas[mask & empty] = warped[mask & empty]
        overlap = mask & (~empty)
        if np.any(overlap):
            canvas[overlap] = ((canvas[overlap].astype(np.float32) + warped[overlap].astype(np.float32)) * 0.5).astype(np.uint8)
    return canvas


def build_orthomosaic(image_paths: list[Path], out_path: Path) -> dict:
    """Stitch overlapping drone photos or keyframes into a top-down orthomosaic JPEG."""
    if len(image_paths) < 2:
        raise ValueError("Provide at least 2 overlapping photos (or a drone video) to stitch an orthomosaic.")

    imgs: list[np.ndarray] = []
    for path in image_paths[:10]:
        img = cv2.imread(str(path))
        if img is not None:
            imgs.append(_resize_max(img, 800))
    if len(imgs) < 2:
        raise ValueError("Could not load at least 2 valid images for orthomosaic stitching.")

    mosaic = None
    method = "opencv_stitcher_scans"
    try:
        stitcher = cv2.Stitcher_create(cv2.Stitcher_SCANS)
        status, pano = stitcher.stitch(imgs)
        if status == cv2.Stitcher_OK and pano is not None and pano.size > 0:
            mosaic = pano
    except Exception:
        mosaic = None

    if mosaic is None:
        method = "sift_planar_homography"
        mosaic = _stitch_via_homography(imgs)

    if mosaic is None:
        raise ValueError(
            "Could not stitch these views into an orthomosaic (insufficient planar overlap). "
            "Upload overlapping top-down aerial photos or an orthophoto exported from OpenDroneMap."
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), mosaic)
    return {
        "path": str(out_path),
        "width": int(mosaic.shape[1]),
        "height": int(mosaic.shape[0]),
        "views_stitched": len(imgs),
        "method": method,
    }
