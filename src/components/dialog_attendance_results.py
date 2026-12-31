import streamlit as st

from src.database.db import create_attendance
from src.pipelines.photo_attendance import confirmed_logs


def show_attendance_result(df, logs):
    present = sum(entry["is_present"] for entry in logs)
    st.subheader(f"{present} present · {len(logs) - present} absent")
    st.write(
        "Check each student’s status before saving. Discard the results to try again."
    )
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        column_order=("Name", "Status", "ID", "Source"),
    )

    discard, save = st.columns(2)
    if discard.button("Discard", width="stretch"):
        st.session_state.voice_attendance_results = None
        st.session_state.attendance_images = []
        st.rerun()

    if save.button(
        "Save attendance", icon=":material/check:", type="primary", width="stretch"
    ):
        try:
            create_attendance(logs)
            st.toast("Attendance saved.")
            st.session_state.attendance_images = []
            st.session_state.voice_attendance_results = None
            st.rerun()
        except Exception:
            st.error("Couldn’t save attendance. Check your connection and try again.")


@st.dialog("Review photo attendance", width="large")
def attendance_result_dialog(rows, previews, subject_id):
    st.write(
        "Green boxes are proposed matches. Check orange boxes and confirm every student marked Review."
    )
    with st.expander(
        "Check faces in photos", expanded=any(notes for _, notes in previews)
    ):
        for number, (image, notes) in enumerate(previews, 1):
            st.image(image, caption=f"Photo {number}", width="stretch")
            if notes:
                st.caption(" · ".join(notes))
    st.caption(
        "Source shows the photo, face number and match distance. Smaller distances mean a closer match."
    )
    edited = st.data_editor(
        rows,
        hide_index=True,
        width="stretch",
        column_order=("Name", "Status", "ID", "Source"),
        disabled=["Name", "ID", "Source"],
        column_config={
            "Status": st.column_config.SelectboxColumn(
                "Status", options=["Review", "Present", "Absent"], required=True
            )
        },
    )
    counts = [
        sum(row["Status"] == status for row in edited)
        for status in ("Present", "Absent", "Review")
    ]
    st.write(f"{counts[0]} present · {counts[1]} absent · {counts[2]} to review")
    discard, save = st.columns(2)
    if discard.button("Discard photos", width="stretch"):
        st.session_state.attendance_images = []
        st.rerun()
    if save.button(
        "Save attendance", type="primary", width="stretch", disabled=bool(counts[2])
    ):
        try:
            logs = confirmed_logs(rows, edited, subject_id)
        except ValueError as exc:
            st.warning(str(exc))
            return
        try:
            create_attendance(logs)
        except Exception:
            st.error("Couldn’t confirm the save. Check Records before trying again.")
            return
        st.session_state.attendance_images = []
        st.toast("Attendance saved.")
        st.rerun()
