"""Turn classroom findings into editable suggestions, never automatic absences."""

from PIL import ImageDraw

from src.pipelines.face_matching import FaceIndex
from src.pipelines.face_pipeline import analyze_class


def preview(image, findings):
    marked = image.copy()
    draw = ImageDraw.Draw(marked)
    notes = []
    for number, finding in enumerate(findings, 1):
        matched = finding.match.status == "matched"
        color = "#08794b" if matched else "#b75500"
        x, y, _, _ = finding.box
        draw.rectangle(finding.box, outline=color, width=max(2, marked.width // 500))
        label = f"{number}"
        size = max(13, marked.width // 85)
        draw.rectangle((x, y, x + len(label) * size, y + size + 4), fill=color)
        draw.text((x + 2, y), label, fill="white", font_size=size)
        if not matched:
            reason = finding.issue or (
                "Unknown" if finding.match.status == "unknown" else "Uncertain match"
            )
            notes.append(f"#{number} · {reason}")
    marked.thumbnail((1100, 1100))
    if not findings:
        notes.append("No faces found. Retake the photo or confirm the roster manually.")
    return marked, notes


def prepare_review(students, photos, checkins=()):
    checked_in = set(checkins)
    roster = {int(s["student_id"]): s for s in students}
    index = FaceIndex(roster.values())
    evidence = {}
    previews = []
    for photo_number, image in enumerate(photos, 1):
        findings = analyze_class(image, index)
        previews.append(preview(image, findings))
        for number, finding in enumerate(findings, 1):
            match = finding.match
            if match.status == "matched":
                evidence.setdefault(match.student_id, []).append(
                    f"Photo {photo_number} #{number} ({match.distance:.3f})"
                )
    rows = []
    for sid, student in roster.items():
        matches = evidence.get(sid, [])
        sources = ["Checked in"] if sid in checked_in else []
        sources.extend(matches)
        if sid in index.invalid_ids:
            sources.append("Check profile")
        elif photos and not matches:
            sources.append("No confirmed face")
        rows.append(
            {
                "ID": sid,
                "Name": student["name"],
                "Status": "Present" if matches else "Review",
                "Source": ", ".join(sources) or "Manual review",
            }
        )
    return rows, previews


def confirmed_logs(rows, edited, subject_id):
    """Only use server-side IDs. Refuse partial reviews and ambiguous values."""
    if (
        not rows
        or len(edited) != len(rows)
        or len({r["ID"] for r in rows}) != len(rows)
    ):
        raise ValueError("The roster changed. Open the review again.")
    logs = []
    for original, decision in zip(rows, edited):
        if original["ID"] != decision["ID"] or decision["Status"] not in (
            "Present",
            "Late",
            "Absent",
        ):
            raise ValueError(
                "Confirm each student as present, late or absent before saving."
            )
        logs.append(
            {
                "student_id": original["ID"],
                "subject_id": subject_id,
                "is_present": decision["Status"] != "Absent",
                "is_late": decision["Status"] == "Late",
            }
        )
    return logs
