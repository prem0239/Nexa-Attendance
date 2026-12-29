import time

import streamlit as st

from src.database.config import supabase
from src.database.db import enroll_student_to_subject


@st.dialog("Join a subject")
def enroll_dialog():
    st.write("Enter the subject code your teacher shared with you.")
    with st.form("join-subject", border=False):
        join_code = st.text_input("Subject code", placeholder="CS101")
        join = st.form_submit_button("Join subject", type="primary", width="stretch")

    if not join:
        return
    if not join_code.strip():
        st.warning("Enter a subject code.")
        return

    res = (
        supabase.table("subjects")
        .select("subject_id, name, subject_code")
        .eq("subject_code", join_code.strip().upper())
        .execute()
    )
    if not res.data:
        st.error("Subject not found. Check the code and try again.")
        return

    subject = res.data[0]
    student_id = st.session_state.student_data["student_id"]
    check = (
        supabase.table("subject_students")
        .select("*")
        .eq("subject_id", subject["subject_id"])
        .eq("student_id", student_id)
        .execute()
    )
    if check.data:
        st.info("You’re already enrolled in this subject.")
    else:
        enroll_student_to_subject(student_id, subject["subject_id"])
        st.success("You’ve joined the subject.")
        time.sleep(1)
        st.rerun()
