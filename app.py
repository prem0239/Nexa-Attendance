import streamlit as st

from src.components.dialog_auto_enroll import auto_enroll_dialog
from src.components.footer import footer
from src.components.header import header
from src.screens.home_screen import home_screen
from src.screens.student_screen import student_screen
from src.screens.teacher_screen import teacher_screen
from src.ui.base_layout import MARK, style_base_layout


def main():
    st.set_page_config(
        page_title="NexaAttend | Live attendance & insights",
        page_icon=MARK,
        layout="wide",
    )
    style_base_layout()

    st.session_state.setdefault("login_type", None)
    join_code = st.query_params.get("join_code")
    if join_code and st.session_state.get("user_role") != "teacher":
        st.session_state.login_type = "student"

    role = st.session_state.login_type
    header(role)
    match role:
        case "teacher":
            teacher_screen()
        case "student":
            student_screen()
        case None:
            home_screen()
    footer()

    if (
        join_code
        and st.session_state.get("is_logged_in")
        and st.session_state.get("user_role") == "student"
    ):
        auto_enroll_dialog(join_code)


main()
