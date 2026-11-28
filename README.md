# SITEFIRST

SITEFIRST is a local web application for drone-based pre-entry inspection and walking-route planning on construction and industrial sites.

A supervisor uploads drone footage, runs YOLO object detection with ByteTrack identities, reviews boxes and trajectories against the video timeline, draws a site map and walking routes, and records a human decision. The AI output is decision support. It does not approve site entry, and it does not measure gas levels or floor strength.

## Architecture

- `frontend/` — React, Vite, Tailwind CSS. Talks to the API through the Vite proxy (`/api` → `http://127.0.0.1:5000`).
- `backend/` — Flask REST API, SQLite, background analysis worker.
- Detection uses Ultralytics YOLO with the ByteTrack tracker (`bytetrack.yaml`). Boxes and IDs come from the model. They are not simulated.
- The original upload is stored under `backend/uploads/videos/`. Annotated video and `tracking.json` are written under `backend/processed/<video>/<job>/`.
- The default weights are COCO `yolov8n.pt`. That model detects person, bicycle, car, motorcycle, bus and truck. It does **not** reliably detect excavators, bulldozers, cranes or forklifts. Put a custom `.pt` file in Settings when you have one.

Coordinates saved from a video are pixels in the frame (origin top-left). They are not GPS. Overlay them on a map only after you use a video frame as the background, or after you save a homography from at least four point pairs.

## Prerequisites

- Python 3.10+ (3.12 is fine)
- Node.js 18+
- A few gigabytes free if PyTorch is not already installed

GPU inference is used when PyTorch can see CUDA and Settings → device is `auto` or `cuda:0`. Otherwise analysis runs on CPU. Increase frame stride for long videos.

## Backend setup

From the project root in PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Or run `.\start-backend.ps1` from the project root. The API listens on `http://127.0.0.1:5000`.

The first analysis downloads `yolov8n.pt` into `backend/models/` if the file is not already there (internet required). You can also download it yourself from the Ultralytics assets release and save it as `backend/models/yolov8n.pt`:

https://github.com/ultralytics/assets/releases

If the weights are missing and cannot be downloaded, the job fails with an error. The app does not substitute dummy detections.

## Frontend setup

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Or run `.\start-frontend.ps1`. Open `http://127.0.0.1:5173`.

## Using the application

1. **My Sites** — a Primary Site is created on first launch. Add or rename sites there. The header site selector scopes the rest of the app.
2. **Drone Footage** — upload MP4, AVI, MOV, MKV, WebM, M4V, WMV or MPEG (up to 2 GB). The page shows filename, size, duration, resolution, frame rate and a preview.
3. **Analyse Video** — starts a background job. Progress, frames processed, frames remaining, detection count and track count come from the job row, which the processor updates while it runs.
4. **AI Video Analysis** — plays the original video and draws stored boxes, IDs, confidence and trails at the current time. Click a timeline event to seek. Adjust confidence, stride, device and classes, then reprocess. Download the annotated video or a CSV.
5. **Object Tracking** — lists each track ID with class, confidence and time span.
6. **Site Map** — upload an aerial image or set a video frame as the background. Add pins and restricted / excavation / loading / machinery / blocked-entrance / pedestrian / warning polygons. Calibrate an aerial image with four or more video-to-map point pairs. **Compare tracks with zones** writes review events when a person or vehicle enters a relevant zone.
7. **Route Planner** — draw Route A, Route B or more, set a pixel width, save, then compare the selection with the selected video. Crossing counts, pedestrian proximity counts, warning-zone overlap and restricted-zone intersections are calculated from stored tracks and the geometry you drew.
8. **Inspections** — create an inspection, add findings and photos, assign ground checks (including the standard gas, floor-strength and walk-down checks), and record hold / ground verification / proceed. Proceed is rejected while open hazard events remain.
9. **Reports** — PDF for an inspection, CSV for detections and tracks.
10. **3D Visualization** — upload a GLB, GLTF or OBJ you already generated (for example from OpenDroneMap). There is no fake reconstruction when a model is absent.

## Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests -q
```

`tests/test_yolo.py` runs a real CPU forward pass. It downloads `yolov8n.pt` on first run. The other tests cover upload validation, database records, route crossings, restricted-zone intervals, tracking ID persistence and PDF generation. A synthetic moving rectangle is not a vehicle, so that test checks that inference returns a real list rather than invented boxes.

## Troubleshooting

- **Analysis stays queued.** Only one worker runs. Check the Flask terminal for errors. Confirm `SITEFIRST_WORKER` is not set to `0`.
- **Model will not load.** Install the requirements, then confirm `backend/models/yolov8n.pt` exists or that the machine can reach GitHub to download it.
- **CUDA requested but no GPU.** Set device to CPU or auto. The job error states this explicitly.
- **No boxes on a video that clearly has vehicles.** Lower the confidence, set frame stride to 1, and confirm the objects match COCO classes. Construction plant needs a custom model.
- **Tracks do not sit on the aerial photo.** That is expected until you calibrate or use a video frame as the map. The UI labels the coordinate system.
- **Annotated download is missing.** The job must finish successfully. If H.264 transcoding fails, the file may be MJPG `.avi` and the job message says so.
- **Upload rejected.** Use a listed extension and a file OpenCV can open. Corrupt or audio-only files are refused.
- **Frontend cannot reach the API.** Start Flask on port 5000 before Vite. The dev server proxies `/api`.

## Data locations

| Path | Contents |
| --- | --- |
| `backend/data/sitefirst.db` | SQLite database |
| `backend/uploads/` | Original videos, maps, 3D models, evidence |
| `backend/processed/` | Annotated video, preview frame, tracking JSON |
| `backend/models/` | YOLO weights |

Override the data root with `SITEFIRST_DATA` and the database file with `SITEFIRST_DB`.
