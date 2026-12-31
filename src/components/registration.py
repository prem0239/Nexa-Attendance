"""Optional academic details and batch pre-registration for a subject."""

from datetime import datetime

import streamlit as st

from src.analytics import IST
from src.database import db
from src.report_files import (
    ROSTER_COLUMNS,
    XLSX,
    enrollment_number,
    read_roster,
    workbook,
)


def student_profile(student):
    st.header("My profile")
    student_id = student["student_id"]
    st.text(f"{student['name']} · Student ID {student_id}")
    st.caption(
        "Academic details are optional. Your enrollment number appears in your teachers’ reports. Only you see semester and department here."
    )
    try:
        details = db.get_profile(student_id)
    except Exception:
        st.error("Couldn’t load your profile.")
        st.button("Refresh profile")
        return
    with st.form(f"academic-profile-{student_id}", border=True):
        number = st.text_input(
            "Enrollment number", value=details["enrollment_number"] or "", max_chars=40
        )
        semester = st.selectbox(
            "Semester",
            [None, *range(1, 21)],
            index=details["semester"] or 0,
            format_func=lambda n: str(n) if n else "Not set",
        )
        department = st.text_input(
            "Department", value=details["department"] or "", max_chars=80
        )
        submitted = st.form_submit_button("Save profile", type="primary")
    if submitted:
        try:
            number = enrollment_number(number) if number.strip() else None
        except ValueError as exc:
            st.warning(str(exc))
            return
        try:
            saved = db.save_profile(
                student_id, number, semester, department.strip() or None
            )
        except Exception:
            saved = False
        if saved:
            st.success("Profile saved.")
        else:
            st.error("Couldn’t confirm your changes. Reopen Profile to check.")


@st.dialog("Register students from Excel", width="large")
def register_class(subject):
    st.text(f"{subject['name']} · {subject['subject_code']}")
    st.write(
        "Fill in names and enrollment numbers as text. Review the preview before creating private registration codes. Students join after signing in or creating their own account."
    )
    st.download_button(
        "Download template",
        workbook([("Roster", ROSTER_COLUMNS, [])]),
        "nexa-roster.xlsx",
        XLSX,
        on_click="ignore",
    )
    upload = st.file_uploader(
        "Completed template · Up to 300 rows",
        type=["xlsx"],
        max_upload_size=1,
        key=f"roster-file-{subject['subject_id']}",
    )
    if not upload:
        return
    try:
        roster = read_roster(upload.getvalue())
    except ValueError as exc:
        st.warning(str(exc))
        return
    except Exception:
        st.warning("Couldn’t read this file. Use a new copy of the Excel template.")
        return
    st.dataframe(roster, hide_index=True, width="stretch")
    st.caption(
        "Only enrollment numbers and invitation details are saved. Re-importing reuses unexpired codes. Students already enrolled with that number are skipped."
    )
    if not st.button("Create registration codes", type="primary"):
        return
    try:
        invites = db.invite_students(
            st.session_state.teacher_data["teacher_id"],
            subject["subject_id"],
            [r["Enrollment number"] for r in roster],
        )
    except Exception:
        st.error(
            "Couldn’t confirm the import. Upload the same sheet again to recover unexpired codes."
        )
        return
    result = []
    for row in roster:
        invite = invites.get(row["Enrollment number"])
        if invite:
            expiry = datetime.fromisoformat(invite["expires_at"]).astimezone(IST)
            result.append(
                {
                    **row,
                    "Subject code": subject["subject_code"],
                    "Registration code": invite["code"],
                    "Expires (IST)": expiry.strftime("%d %b %Y %H:%M"),
                }
            )
    if not result:
        st.info("All these numbers are already enrolled.")
        return
    st.success(
        f"{len(result)} invitations ready · {len(roster) - len(result)} already enrolled"
    )
    st.write(
        "Give each student only their own row. New codes expire in 14 days. Students save their matching enrollment number in Profile, then enter both codes in Join subject."
    )
    st.download_button(
        "Download private invitations",
        workbook([("Invitations", list(result[0]), result)]),
        "nexa-private-invitations.xlsx",
        XLSX,
        on_click="ignore",
        type="primary",
    )
