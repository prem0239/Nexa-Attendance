import time

import streamlit as st

from src.database.config import supabase
from src.database.db import enroll_student_to_subject


def dismiss_invite():
    if "join_code" in st.query_params:
        del st.query_params["join_code"]


def close_invite():
    dismiss_invite()
    st.rerun()


@st.dialog("Subject invitation", on_dismiss=dismiss_invite)
def auto_enroll_dialog(subject_code):
    student_id = st.session_state.student_data["student_id"]

    res = (
        supabase.table("subjects")
        .select("subject_id, name")
        .eq("subject_code", subject_code)
        .execute()
    )
    if not res.data:
        st.error("Subject not found. Ask your teacher for a new invitation.")
        if st.button("Close", width="stretch"):
            close_invite()
        return
    subject = res.data[0]
    check = (
        supabase.table("subject_students")
        .select("*")
        .eq("subject_id", subject["subject_id"])
        .eq("student_id", student_id)
        .execute()
    )
    if check.data:
        st.info("You’re already enrolled in this subject.")
        if st.button("Close", width="stretch"):
            close_invite()
        return

    st.text(f"Would you like to join {subject['name']}?")
    cancel, join = st.columns(2)
    if cancel.button("Cancel", width="stretch"):
        close_invite()
    if join.button("Join subject", type="primary", width="stretch"):
        enroll_student_to_subject(student_id, subject["subject_id"])
        st.success("You’ve joined the subject.")
        time.sleep(2)
        close_invite()
