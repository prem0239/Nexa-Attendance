from collections import Counter
from uuid import uuid4

import streamlit as st

from src import report_options
from src.components.classroom import clear_attendance
from src.database.classroom import ClassroomError, create_attendance
from src.pipelines.photo_attendance import confirmed_logs


def review_editor(
    rows, subject_id, token, *, mode="single", revision=None, discard="Discard", on_discard=None
):
    """Keep IDs and the save token on the server across dialog reruns."""
    statuses = ["Review", "Present", "Absent"]
    if report_options.EXTENDED:
        statuses.insert(2, "Late")
    edited = st.data_editor(
        rows,
        key=f"roll-{token}-{revision}",
        hide_index=True,
        width="stretch",
        column_order=("Name", "Status", "ID", "Source"),
        disabled=["Name", "ID", "Source"],
        column_config={
            "Status": st.column_config.SelectboxColumn(
                "Status", options=statuses, required=True
            )
        },
    )
    counts = Counter(row["Status"] for row in edited)
    st.write(" · ".join(f"{counts[s]} {s.lower()}" for s in statuses[1:]) + f" · {counts['Review']} to review")
    if report_options.EXTENDED:
        st.caption("Late counts as attended. Check each status before saving.")
    is_edit = mode == "edit"
    cancel, save = st.columns(2)
    if cancel.button(discard, width="stretch"):
        if on_discard is not None:
            on_discard()
        elif not is_edit:
            clear_attendance()
        st.rerun()
    if save.button(
        "Save corrections" if is_edit else "Save attendance",
        type="primary",
        width="stretch",
        disabled=bool(counts["Review"]) or not rows,
    ):
        try:
            if any(row["Status"] not in statuses for row in edited):
                raise ValueError("Choose a valid status for every student.")
            logs = confirmed_logs(rows, edited, subject_id)
            outcome = create_attendance(
                logs,
                teacher_id=st.session_state.teacher_data["teacher_id"],
                session_id=token,
                mode=mode,
                revision=revision,
            )
        except (ValueError, ClassroomError) as exc:
            st.warning(str(exc))
            return
        except Exception:
            st.error("Couldn’t confirm the save. Check Records before trying again.")
            return
        if not is_edit:
            clear_attendance()
        if outcome == "saved_before":
            st.toast("Already saved. Check Records for the saved decisions.")
        else:
            st.toast("Corrections saved." if is_edit else "Attendance saved.")
        st.rerun()


def attendance_result_dialog(rows, previews, subject_id, session_id=None):
    # Generate once, outside the dialog fragment. A network retry reuses this ID.
    _review_dialog(
        rows,
        previews,
        subject_id,
        session_id or str(uuid4()),
        "timed" if session_id else "single",
    )


@st.dialog("Review attendance", width="large")
def _review_dialog(rows, previews, subject_id, token, mode):
    if previews:
        st.write(
            "Green boxes suggest matches. Check orange boxes and unknown faces against the class."
        )
        with st.expander(
            "Check faces in photos", expanded=any(notes for _, notes in previews)
        ):
            for number, (image, notes) in enumerate(previews, 1):
                st.image(image, caption=f"Photo {number}", width="stretch")
                if notes:
                    st.caption(" · ".join(notes))
        st.caption(
            "The source shows the photo and face number. A smaller distance means a closer match."
        )
    if mode == "timed":
        st.caption(
            "A student check-in alone needs your confirmation. Verify each student in the room."
        )
    st.write("Select a Status cell to correct it. Resolve every Review before saving.")
    review_editor(
        rows,
        subject_id,
        token,
        mode=mode,
        discard="Discard photos" if previews else "Back",
    )


@st.dialog("Correct saved attendance", width="large")
def correction_dialog(rows, subject_id, session_id, revision, label):
    st.text(label)
    st.write(
        "Change a status to update the original class. The class count stays the same."
    )
    review_editor(
        rows, subject_id, session_id, mode="edit", revision=revision, discard="Cancel"
    )
