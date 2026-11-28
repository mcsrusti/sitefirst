"""Inspection PDF and CSV exports built from stored records."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor("#0B1F3A")
MINT = colors.HexColor("#1F8A70")
LIGHT = colors.HexColor("#F4F7FB")
CELL_STYLE = ParagraphStyle(name="Cell", fontName="Helvetica", fontSize=8, leading=10, textColor=colors.HexColor("#1E293B"))
HEAD_STYLE = ParagraphStyle(name="CellHead", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white)


def _esc(value) -> str:
    if value in (None, ""):
        return "—"
    return escape(str(value))


def _p(text, style):
    return Paragraph(_esc(text), style)


def build_inspection_pdf(bundle: dict) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title="SITEFIRST inspection report",
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Brand", fontName="Helvetica-Bold", fontSize=16, textColor=NAVY, spaceAfter=2))
    styles.add(ParagraphStyle(name="Sub", fontName="Helvetica", fontSize=9, textColor=colors.HexColor("#355070"), spaceAfter=8))
    styles.add(ParagraphStyle(name="H", fontName="Helvetica-Bold", fontSize=12, textColor=NAVY, spaceBefore=10, spaceAfter=4))
    styles.add(ParagraphStyle(name="Body2", fontName="Helvetica", fontSize=9, leading=12, textColor=colors.HexColor("#1E293B")))
    styles.add(ParagraphStyle(name="Warn", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=colors.HexColor("#7C2D12")))

    inspection = bundle["inspection"]
    site = bundle["site"]
    video = bundle.get("video") or {}
    story = [
        Paragraph("SITEFIRST", styles["Brand"]),
        Paragraph("Drone-Based Pre-Entry Inspection &amp; Route Planning", styles["Sub"]),
        Paragraph(
            "AI analysis is decision support only. It does not approve site entry. "
            "Gas levels, floor strength and other physical conditions are not detected from ordinary drone video.",
            styles["Warn"],
        ),
        Spacer(1, 4 * mm),
        Paragraph("Site and inspection", styles["H"]),
    ]
    story.append(
        _table(
            [
                ["Site", site.get("name"), "Location", site.get("location") or "—"],
                ["Inspection", inspection.get("name"), "Status", inspection.get("status")],
                ["Work area", inspection.get("work_area") or "—", "Date", inspection.get("inspection_date") or "—"],
                ["Supervisor", inspection.get("supervisor_name") or "—", "Video", video.get("original_name") or "—"],
                ["Entrance", inspection.get("entrance") or "—", "Destination", inspection.get("destination") or "—"],
            ]
        )
    )
    story.append(Paragraph("Job description", styles["H"]))
    story.append(_p(inspection.get("job_description"), styles["Body2"]))

    story.append(Paragraph("Crew pre-entry briefing summary", styles["H"]))
    open_hazards = [h for h in (bundle.get("hazards") or []) if h.get("status") == "open"]
    pending_checks = [c for c in (bundle.get("checks") or []) if c.get("status") == "pending"]
    decision_obj = bundle.get("decision")
    briefing_lines = [
        ["Entry point", (decision_obj or {}).get("entrance") or inspection.get("entrance") or "Not assigned",
         "Destination", inspection.get("destination") or "Not specified"],
        ["Preferred route", bundle.get("route_name") or (decision_obj or {}).get("route_id") or "Not selected",
         "Supervisor decision", (decision_obj or {}).get("decision") or "Pending"],
        ["Open hazard reviews", len(open_hazards),
         "Pending ground checks", len(pending_checks)],
    ]
    story.append(_table(briefing_lines))

    story.append(Paragraph("Footage &amp; map version", styles["H"]))
    if video:
        duration = video.get("duration_sec")
        story.append(
            _table(
                [
                    ["File", video.get("original_name"), "Duration (s)", f"{duration:.1f}" if duration else "—"],
                    ["Source / Drone", video.get("source") or "—", "Capture date", video.get("capture_date") or "—"],
                    ["Resolution", f"{video.get('width') or '—'} × {video.get('height') or '—'}", "FPS", video.get("fps") or "—"],
                    ["Uploaded", video.get("created_at"), "Status", video.get("status")],
                ]
            )
        )
    else:
        story.append(Paragraph("No drone footage was linked to this inspection.", styles["Body2"]))

    story.append(Paragraph("Detection statistics", styles["H"]))
    summary = bundle.get("summary") or {}
    if summary:
        story.append(_table([["Class", "Tracked objects"]] + [[k, v] for k, v in summary.items()]))
    else:
        story.append(Paragraph("No completed tracking summary is stored for the linked video.", styles["Body2"]))

    story.append(Paragraph("Tracked objects", styles["H"]))
    track_rows = [["ID", "Class", "Confidence", "First (s)", "Last (s)", "Points"]]
    for track in bundle.get("tracks") or []:
        track_rows.append(
            [
                track["track_id"],
                track["class_name"],
                track.get("avg_confidence"),
                track.get("first_timestamp"),
                track.get("last_timestamp"),
                track.get("point_count"),
            ]
        )
    story.append(_table(track_rows) if len(track_rows) > 1 else Paragraph("No tracks stored.", styles["Body2"]))

    story.append(Paragraph("Potential conflicts and zone events", styles["H"]))
    story.append(
        Paragraph(
            "These rows are flagged for supervisor review. A detection alone does not mean a vehicle is dangerous.",
            styles["Body2"],
        )
    )
    hazard_rows = [["Type", "Track", "Start (s)", "End (s)", "Status"]]
    for hazard in bundle.get("hazards") or []:
        hazard_rows.append(
            [
                hazard["event_type"],
                hazard.get("track_id"),
                hazard.get("timestamp"),
                hazard.get("end_timestamp"),
                hazard.get("status"),
            ]
        )
    story.append(_table(hazard_rows) if len(hazard_rows) > 1 else Paragraph("No hazard events recorded.", styles["Body2"]))

    story.append(Paragraph("Route comparison", styles["H"]))
    comparison = bundle.get("comparison")
    if comparison:
        parsed = comparison["results"] if isinstance(comparison["results"], dict) else json.loads(comparison["results"])
        route_rows = [["Route", "Vehicle crossings", "Pedestrian conflicts", "Warning overlap (s)", "Restricted zones"]]
        for route in parsed.get("routes") or []:
            route_rows.append(
                [
                    route["route_name"],
                    route["observed_vehicle_crossings"],
                    route["potential_pedestrian_conflicts"],
                    route["warning_area_overlap_seconds"],
                    route["restricted_zones_intersected"],
                ]
            )
        story.append(_table(route_rows))
        rec = parsed.get("recommendation")
        if rec:
            story.append(Spacer(1, 2 * mm))
            story.append(_p(f"{rec.get('summary')} ({rec.get('note')})", styles["Body2"]))
    else:
        story.append(Paragraph("No route comparison has been saved.", styles["Body2"]))

    preview = bundle.get("preview_path")
    if preview and Path(preview).exists():
        story.append(Paragraph("Evidence frame", styles["H"]))
        story.append(Paragraph("Frame with the most detections during analysis. Timestamps refer to the original video.", styles["Body2"]))
        story.append(Spacer(1, 2 * mm))
        from PIL import Image as PILImage

        with PILImage.open(preview) as image:
            ratio = image.size[1] / max(image.size[0], 1)
        story.append(Image(preview, width=160 * mm, height=160 * mm * ratio))

    story.append(Paragraph("Ground verification checklist", styles["H"]))
    story.append(
        Paragraph(
            "Items marked physical must be checked on the ground. Drone video is not evidence for gas or structural strength.",
            styles["Body2"],
        )
    )
    check_rows = [["Check", "Assignee", "Priority", "Due", "Status", "Physical"]]
    for check in bundle.get("checks") or []:
        check_rows.append(
            [
                check["description"],
                check.get("assignee") or "—",
                check.get("priority"),
                check.get("due_date") or "—",
                check.get("status"),
                "Yes" if check.get("requires_physical") else "No",
            ]
        )
    story.append(_table(check_rows) if len(check_rows) > 1 else Paragraph("No ground checks assigned.", styles["Body2"]))

    story.append(Paragraph("Supervisor decision history", styles["H"]))
    decisions = bundle.get("decisions") or ([bundle["decision"]] if bundle.get("decision") else [])
    if decisions:
        dec_rows = [["Decision", "Supervisor", "Route", "Footage", "Map version", "When", "Reason"]]
        for dec in decisions:
            dec_rows.append(
                [
                    dec["decision"],
                    dec.get("supervisor_name") or "—",
                    dec.get("route_name") or bundle.get("route_name") or dec.get("route_id") or "—",
                    dec.get("video_name") or video.get("original_name") or "—",
                    dec.get("map_version_label") or (f"v{dec['survey_version']}" if dec.get("survey_version") else "—"),
                    dec["created_at"],
                    dec.get("reason") or "—",
                ]
            )
        story.append(_table(dec_rows))
    else:
        story.append(Paragraph("No supervisor decision has been recorded.", styles["Body2"]))

    story.append(Paragraph("Corrective actions &amp; verification", styles["H"]))
    action_rows = [["Action", "Type", "Owner", "Status", "Verifier", "Evidence"]]
    for action in bundle.get("actions") or []:
        action_rows.append(
            [
                action["description"],
                (action.get("action_type") or "other").replace("_", " "),
                action.get("assignee") or "—",
                action["status"],
                action.get("verifier_name") or "—",
                "Attached" if action.get("evidence_path") else "—",
            ]
        )
    story.append(_table(action_rows) if len(action_rows) > 1 else Paragraph("No corrective actions.", styles["Body2"]))

    refs = bundle.get("evidence_references") or []
    if refs:
        story.append(Paragraph("Evidence references", styles["H"]))
        ref_rows = [["Kind", "Label", "API reference"]]
        for ref in refs:
            ref_rows.append([ref.get("kind"), ref.get("label"), ref.get("url")])
        story.append(_table(ref_rows))

    story.append(Spacer(1, 6 * mm))
    story.append(_p(f"Generated {bundle.get('generated_at')}", styles["Sub"]))
    doc.build(story)
    return buffer.getvalue()


def build_handover_pdf(handover: dict) -> bytes:
    """Build a focused shift handover & pre-job crew briefing PDF."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title="SITEFIRST shift handover",
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="HBrand", fontName="Helvetica-Bold", fontSize=16, textColor=NAVY, spaceAfter=2))
    styles.add(ParagraphStyle(name="HSub", fontName="Helvetica", fontSize=9, textColor=colors.HexColor("#355070"), spaceAfter=8))
    styles.add(ParagraphStyle(name="HH", fontName="Helvetica-Bold", fontSize=12, textColor=NAVY, spaceBefore=10, spaceAfter=4))
    styles.add(ParagraphStyle(name="HBody", fontName="Helvetica", fontSize=9, leading=12, textColor=colors.HexColor("#1E293B")))

    insp = handover["inspection"]
    site = handover["site"]
    dec = handover.get("latest_decision") or {}
    video = handover.get("video") or {}
    story = [
        Paragraph("SITEFIRST — Shift Handover &amp; Pre-Job Briefing", styles["HBrand"]),
        _p(f"Site: {site.get('name')} | Inspection: {insp.get('name')} | Generated: {handover.get('generated_at')}", styles["HSub"]),
        Paragraph("Entry plan &amp; site state", styles["HH"]),
        _table(
            [
                ["Work area", handover.get("work_area") or "—", "Selected entrance", handover.get("selected_entrance") or "—"],
                ["Selected route", handover.get("selected_route") or "—", "Destination", handover.get("destination") or "—"],
                ["Latest decision", dec.get("decision") or "Pending", "Supervisor", dec.get("supervisor_name") or "—"],
                ["Footage used", video.get("original_name") or "—", "Map version", handover.get("map_version") or "—"],
            ]
        ),
        Paragraph("Open hazards awaiting review", styles["HH"]),
    ]
    haz_rows = [["Type", "Track", "Timestamp", "Status"]]
    for h in handover.get("open_hazards") or []:
        haz_rows.append([h.get("event_type"), h.get("track_id"), h.get("timestamp"), h.get("status")])
    story.append(_table(haz_rows) if len(haz_rows) > 1 else Paragraph("No open hazards.", styles["HBody"]))

    story.append(Paragraph("Corrective actions &amp; owners", styles["HH"]))
    act_rows = [["Action", "Owner", "Due", "Status"]]
    for a in handover.get("open_actions") or []:
        act_rows.append([a.get("description"), a.get("assignee") or "Unassigned", a.get("due_date") or "—", a.get("status")])
    story.append(_table(act_rows) if len(act_rows) > 1 else Paragraph("No open corrective actions.", styles["HBody"]))

    story.append(Paragraph("Pending ground checks", styles["HH"]))
    chk_rows = [["Check", "Assignee", "Priority", "Due"]]
    for c in handover.get("pending_ground_checks") or []:
        chk_rows.append([c.get("description"), c.get("assignee") or "Unassigned", c.get("priority"), c.get("due_date") or "—"])
    story.append(_table(chk_rows) if len(chk_rows) > 1 else Paragraph("No pending ground checks.", styles["HBody"]))

    story.append(Paragraph("Evidence references", styles["HH"]))
    ref_rows = [["Type", "Description", "Reference"]]
    for ref in handover.get("evidence_references") or []:
        ref_rows.append([ref.get("kind"), ref.get("label"), ref.get("url")])
    story.append(_table(ref_rows) if len(ref_rows) > 1 else Paragraph("No evidence files linked.", styles["HBody"]))

    doc.build(story)
    return buffer.getvalue()


def _table(data):
    wrapped = []
    for row_idx, row in enumerate(data):
        style = HEAD_STYLE if row_idx == 0 else CELL_STYLE
        wrapped.append([_p(cell, style) for cell in row])
    table = Table(wrapped, hAlign="LEFT", repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("BACKGROUND", (0, 1), (-1, -1), LIGHT),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D5DEE8")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def rows_to_csv(headers: list[str], records: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=headers, extrasaction="ignore")
    writer.writeheader()
    for record in records:
        writer.writerow(record)
    return buffer.getvalue().encode("utf-8")


def build_attendance_pdf(rows: list[dict], title: str, subtitle: str, generated_at: str) -> bytes:
    """Build a standalone site attendance PDF report separate from drone inspection reports."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=title,
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ABrand", fontName="Helvetica-Bold", fontSize=16, textColor=NAVY, spaceAfter=2))
    styles.add(ParagraphStyle(name="ASub", fontName="Helvetica", fontSize=9, textColor=colors.HexColor("#355070"), spaceAfter=8))
    styles.add(ParagraphStyle(name="ABody", fontName="Helvetica", fontSize=9, leading=12, textColor=colors.HexColor("#1E293B")))

    story = [
        _p(f"SITEFIRST — {title}", styles["ABrand"]),
        _p(subtitle, styles["ASub"]),
        Spacer(1, 3 * mm),
    ]
    table_rows = [["Worker", "Worker ID", "Site", "Date", "Entry time", "Exit time", "Duration (min)", "Status"]]
    for row in rows:
        table_rows.append([
            row.get("worker_name") or "—",
            row.get("worker_code") or "—",
            row.get("site_name") or "—",
            row.get("entry_date") or "—",
            row.get("entry_time") or "—",
            row.get("exit_time") or "—",
            row.get("duration_minutes") if row.get("duration_minutes") is not None else "—",
            row.get("entry_status") or "—",
        ])
    story.append(_table(table_rows) if len(table_rows) > 1 else Paragraph("No attendance records matched the selected filter.", styles["ABody"]))
    story.append(Spacer(1, 5 * mm))
    story.append(_p(f"Generated {generated_at}", styles["ASub"]))
    doc.build(story)
    return buffer.getvalue()
