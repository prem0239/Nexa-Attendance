import streamlit as st

from src.database.db import enroll_student_to_subject, find_subject_by_code, is_enrolled
from src.subject_codes import SubjectCodeError, code_from_input


def check_invitation(code, student_id):
    """Both entry points use the same lookup and enrollment checks."""
    try:
        subject = find_subject_by_code(code)
        if subject is None:
            st.error(
                "No subject matches this code. Check the code or ask your teacher for the invitation link."
            )
            return None
        if is_enrolled(student_id, subject["subject_id"]):
            st.info("You’re already enrolled in this subject.")
            return None
        return subject
    except SubjectCodeError as exc:
        st.warning(str(exc))
    except Exception:
        st.error("Couldn’t check this subject right now. Please try again.")
    return None


def join_subject(student_id, subject):
    try:
        enroll_student_to_subject(student_id, subject["subject_id"])
    except Exception:
        st.error("Couldn’t confirm enrollment. Check My subjects before trying again.")
        return False
    st.toast("You’ve joined the subject.")
    return True


@st.dialog("Join a subject")
def enroll_dialog():
    st.write(
        "Enter your teacher’s subject code or paste the invitation link. Uppercase and lowercase both work."
    )
    with st.form("join-subject", border=False):
        value = st.text_input("Subject code or invitation link", placeholder="CS101")
        join = st.form_submit_button("Join subject", type="primary", width="stretch")
    if not join:
        return
    try:
        code = code_from_input(value)
    except SubjectCodeError as exc:
        st.warning(str(exc))
        return
    student_id = st.session_state.student_data["student_id"]
    subject = check_invitation(code, student_id)
    if subject and join_subject(student_id, subject):
        st.rerun()
