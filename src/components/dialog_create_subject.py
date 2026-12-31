import streamlit as st

from src.database.db import create_subject
from src.subject_codes import SubjectCodeError


@st.dialog("Create subject")
def create_subject_dialog(teacher_id):
    st.write(
        "Choose a unique subject code. Students can enter it in uppercase or lowercase."
    )
    with st.form("create-subject", border=False):
        sub_name = st.text_input("Subject name", placeholder="Computer Science")
        sub_code = st.text_input("Subject code", placeholder="CS101")
        sub_section = st.text_input("Section", placeholder="A")
        create = st.form_submit_button(
            "Create subject", type="primary", width="stretch"
        )

    if create:
        if not all(field.strip() for field in (sub_code, sub_name, sub_section)):
            st.warning("Please complete all fields.")
            return
        try:
            create_subject(sub_code, sub_name, sub_section, teacher_id)
            st.toast("Subject created.")
            st.rerun()
        except SubjectCodeError as exc:
            st.warning(str(exc))
        except Exception:
            st.error("Couldn’t create this subject. Check the code and try again.")
