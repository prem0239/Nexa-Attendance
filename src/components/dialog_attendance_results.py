import streamlit as st

from src.database.db import create_attendance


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


@st.dialog("Review attendance", width="large")
def attendance_result_dialog(df, logs):
    show_attendance_result(df, logs)
