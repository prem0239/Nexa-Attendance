import streamlit as st

from src.components.dialog_enroll import check_invitation, join_subject


def dismiss_invite():
    if "join_code" in st.query_params:
        del st.query_params["join_code"]


def close_invite():
    dismiss_invite()
    st.rerun()


@st.dialog("Subject invitation", on_dismiss=dismiss_invite)
def auto_enroll_dialog(subject_code):
    student_id = st.session_state.student_data["student_id"]
    subject = check_invitation(subject_code, student_id)
    if not subject:
        if st.button("Close", width="stretch"):
            close_invite()
        return

    st.text(f"Would you like to join {subject['name']} (section {subject['section']})?")
    cancel, join = st.columns(2)
    if cancel.button("Cancel", width="stretch"):
        close_invite()
    if join.button(
        "Join subject",
        type="primary",
        width="stretch",
        key=f"join-{subject['subject_id']}",
    ):
        if join_subject(student_id, subject):
            close_invite()
