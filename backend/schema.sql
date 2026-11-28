PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    full_name TEXT NOT NULL DEFAULT '',
    email TEXT,
    phone TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'worker',
    account_status TEXT NOT NULL DEFAULT 'active',
    worker_code TEXT NOT NULL DEFAULT '',
    updated_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sites (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    location TEXT,
    description TEXT,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    entry_status TEXT NOT NULL DEFAULT 'open',
    restriction_reason TEXT NOT NULL DEFAULT '',
    safety_announcements TEXT NOT NULL DEFAULT '',
    allow_supervisor_override INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS site_members (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    assigned_role TEXT NOT NULL DEFAULT 'worker',
    can_edit_decisions INTEGER NOT NULL DEFAULT 0,
    assigned_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    UNIQUE (site_id, user_id)
);

CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    original_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    path TEXT NOT NULL,
    size_bytes INTEGER,
    duration_sec REAL,
    width INTEGER,
    height INTEGER,
    fps REAL,
    source TEXT NOT NULL DEFAULT '',
    capture_date TEXT NOT NULL DEFAULT '',
    uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    shared_with_team INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'uploaded',
    latest_job_id INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    progress REAL NOT NULL DEFAULT 0,
    frames_total INTEGER NOT NULL DEFAULT 0,
    frames_done INTEGER NOT NULL DEFAULT 0,
    frames_inferred INTEGER NOT NULL DEFAULT 0,
    detection_count INTEGER NOT NULL DEFAULT 0,
    track_count INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    error TEXT,
    confidence REAL,
    class_filter TEXT,
    frame_stride INTEGER,
    device TEXT,
    model_path TEXT,
    annotated_path TEXT,
    tracking_path TEXT,
    preview_path TEXT,
    started_at TEXT,
    finished_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    frame INTEGER NOT NULL,
    timestamp REAL NOT NULL,
    track_id INTEGER,
    class_id INTEGER,
    class_name TEXT NOT NULL,
    confidence REAL,
    x1 REAL, y1 REAL, x2 REAL, y2 REAL
);

CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL,
    class_name TEXT NOT NULL,
    class_id INTEGER,
    avg_confidence REAL,
    first_frame INTEGER,
    last_frame INTEGER,
    first_timestamp REAL,
    last_timestamp REAL,
    point_count INTEGER,
    UNIQUE (job_id, track_id)
);

CREATE TABLE IF NOT EXISTS tracking_events (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    track_id INTEGER,
    event_type TEXT NOT NULL,
    class_name TEXT,
    frame INTEGER,
    timestamp REAL,
    x REAL,
    y REAL,
    details TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS site_maps (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL UNIQUE REFERENCES sites(id) ON DELETE CASCADE,
    image_path TEXT,
    width INTEGER,
    height INTEGER,
    coordinate_mode TEXT NOT NULL DEFAULT 'aerial_pixels',
    homography TEXT,
    calibration_points TEXT,
    meters_per_pixel REAL,
    source_video_id INTEGER,
    current_survey_id INTEGER,
    version_num INTEGER NOT NULL DEFAULT 1,
    model_path TEXT,
    model_name TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS site_surveys (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    label TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'aerial_image',
    source_name TEXT NOT NULL DEFAULT '',
    capture_date TEXT NOT NULL DEFAULT '',
    image_path TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL,
    coordinate_mode TEXT NOT NULL DEFAULT 'aerial_pixels',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS survey_changes (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    older_survey_id INTEGER NOT NULL REFERENCES site_surveys(id) ON DELETE CASCADE,
    newer_survey_id INTEGER NOT NULL REFERENCES site_surveys(id) ON DELETE CASCADE,
    inspection_id INTEGER REFERENCES inspections(id) ON DELETE SET NULL,
    route_id INTEGER REFERENCES routes(id) ON DELETE SET NULL,
    change_type TEXT NOT NULL DEFAULT 'new_obstruction',
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    x REAL NOT NULL,
    y REAL NOT NULL,
    side TEXT NOT NULL DEFAULT 'newer',
    status TEXT NOT NULL DEFAULT 'open',
    created_by TEXT NOT NULL DEFAULT '',
    reopened_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS map_pins (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    label TEXT,
    pin_type TEXT,
    x REAL,
    y REAL,
    z REAL,
    space TEXT NOT NULL DEFAULT 'map2d',
    notes TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS zones (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    zone_type TEXT NOT NULL,
    polygon TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inspections (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL,
    supervisor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    shared_with_team INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    work_area TEXT,
    job_description TEXT,
    inspection_date TEXT,
    supervisor_name TEXT,
    entrance TEXT,
    destination TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY,
    inspection_id INTEGER NOT NULL REFERENCES inspections(id) ON DELETE CASCADE,
    description TEXT,
    timestamp REAL,
    photo_path TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS routes (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    inspection_id INTEGER REFERENCES inspections(id) ON DELETE SET NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    entrance TEXT NOT NULL DEFAULT '',
    destination TEXT NOT NULL DEFAULT '',
    points TEXT NOT NULL,
    width REAL NOT NULL DEFAULT 24,
    approval_status TEXT NOT NULL DEFAULT 'pending',
    approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    approved_at TEXT,
    safety_recommendation TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS route_comparisons (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    inspection_id INTEGER REFERENCES inspections(id) ON DELETE SET NULL,
    video_id INTEGER REFERENCES videos(id) ON DELETE SET NULL,
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    results TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hazard_events (
    id INTEGER PRIMARY KEY,
    site_id INTEGER REFERENCES sites(id) ON DELETE CASCADE,
    video_id INTEGER REFERENCES videos(id) ON DELETE CASCADE,
    job_id INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
    inspection_id INTEGER REFERENCES inspections(id) ON DELETE SET NULL,
    reported_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    assigned_to INTEGER REFERENCES users(id) ON DELETE SET NULL,
    verified_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    track_id INTEGER,
    other_track_id INTEGER,
    event_type TEXT NOT NULL,
    class_name TEXT,
    timestamp REAL,
    end_timestamp REAL,
    x REAL,
    y REAL,
    status TEXT NOT NULL DEFAULT 'open',
    description TEXT NOT NULL DEFAULT '',
    evidence_path TEXT,
    notes TEXT,
    details TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ground_checks (
    id INTEGER PRIMARY KEY,
    site_id INTEGER REFERENCES sites(id) ON DELETE CASCADE,
    inspection_id INTEGER REFERENCES inspections(id) ON DELETE CASCADE,
    assigned_to INTEGER REFERENCES users(id) ON DELETE SET NULL,
    assigned_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    completed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    completed_at TEXT,
    description TEXT NOT NULL,
    assignee TEXT,
    priority TEXT NOT NULL DEFAULT 'medium',
    due_date TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    evidence_path TEXT,
    notes TEXT,
    requires_physical INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY,
    inspection_id INTEGER NOT NULL REFERENCES inspections(id) ON DELETE CASCADE,
    decision TEXT NOT NULL,
    route_id INTEGER,
    video_id INTEGER,
    survey_id INTEGER,
    map_version_label TEXT NOT NULL DEFAULT '',
    entrance TEXT,
    reason TEXT,
    supervisor_name TEXT,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    follow_ups TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS corrective_actions (
    id INTEGER PRIMARY KEY,
    inspection_id INTEGER NOT NULL REFERENCES inspections(id) ON DELETE CASCADE,
    decision_id INTEGER REFERENCES decisions(id) ON DELETE SET NULL,
    route_id INTEGER REFERENCES routes(id) ON DELETE SET NULL,
    action_type TEXT NOT NULL DEFAULT 'other',
    description TEXT NOT NULL,
    assignee TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    due_date TEXT,
    evidence_path TEXT,
    verifier_name TEXT NOT NULL DEFAULT '',
    verification_notes TEXT NOT NULL DEFAULT '',
    verified_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY,
    site_id INTEGER,
    video_id INTEGER,
    inspection_id INTEGER,
    event_type TEXT NOT NULL,
    message TEXT NOT NULL,
    payload TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS qr_sessions (
    id INTEGER PRIMARY KEY,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    token_hash TEXT NOT NULL UNIQUE,
    token_enc TEXT NOT NULL DEFAULT '',
    session_type TEXT NOT NULL CHECK(session_type IN ('entry', 'exit')),
    duration_minutes INTEGER NOT NULL DEFAULT 15,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS site_entry_logs (
    id INTEGER PRIMARY KEY,
    worker_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    qr_session_id INTEGER REFERENCES qr_sessions(id) ON DELETE SET NULL,
    exit_qr_session_id INTEGER REFERENCES qr_sessions(id) ON DELETE SET NULL,
    entry_time TEXT,
    exit_time TEXT,
    entry_status TEXT NOT NULL DEFAULT 'inside',
    verification_status TEXT NOT NULL DEFAULT 'AUTHORIZED',
    rejection_reason TEXT NOT NULL DEFAULT '',
    override_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    override_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    site_id INTEGER REFERENCES sites(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    link_path TEXT NOT NULL DEFAULT '',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    site_id INTEGER REFERENCES sites(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    record_type TEXT NOT NULL DEFAULT '',
    record_id INTEGER,
    details TEXT NOT NULL DEFAULT '',
    ip_address TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_videos_site ON videos(site_id);
CREATE INDEX IF NOT EXISTS idx_jobs_video ON jobs(video_id);
CREATE INDEX IF NOT EXISTS idx_detections_job ON detections(job_id);
CREATE INDEX IF NOT EXISTS idx_tracks_job ON tracks(job_id);
CREATE INDEX IF NOT EXISTS idx_events_job ON tracking_events(job_id);
CREATE INDEX IF NOT EXISTS idx_hazards_video ON hazard_events(video_id);
CREATE INDEX IF NOT EXISTS idx_activity_created ON activity_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_site_members_site_user ON site_members(site_id, user_id);
CREATE INDEX IF NOT EXISTS idx_qr_sessions_site ON qr_sessions(site_id, session_type);
CREATE INDEX IF NOT EXISTS idx_entry_logs_worker_site ON site_entry_logs(worker_id, site_id, entry_status);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_audit_logs_ts ON audit_logs(timestamp);
