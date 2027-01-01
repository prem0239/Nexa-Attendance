import streamlit as st

from src.components.assistant import preview
from src.components.reports import calculator
from src.components.live_classroom import preview_scan
from src.ui.base_layout import UI_DIR


@st.dialog("Plan your attendance", width="large")
def public_calculator():
    calculator()


def portal_card(role, description):
    with st.container(key=f"{role}-portal", border=True, gap=None):
        st.image(UI_DIR / "portals.webp", width="stretch")
        with st.container(key=f"{role}-details"):
            st.html(f"<h2>{role.title()} portal</h2><p>{description}</p>")
            if st.button(
                f"Continue as {role}",
                type="primary",
                icon=":material/arrow_forward:",
                icon_position="right",
                width="stretch",
            ):
                st.session_state.login_type = role
                st.rerun()


def home_screen():
    with st.container(key="welcome"):
        st.html(
            '<div class="intro"><h1>Welcome to <span>NexaAttend</span></h1>'
            "<p>Choose your portal to sign in or create an account.</p></div>"
        )
        student, teacher = st.columns(2, gap="medium")
        with student:
            portal_card(
                "student",
                "Sign in with one photo, join subjects and check in during class.",
            )
        with teacher:
            portal_card(
                "teacher",
                "Open a session, review class photos or voice roll calls, and correct records.",
            )
        with st.container(key="welcome-calc", horizontal=True, horizontal_alignment="center"):
            if st.button(
                "Attendance calculator", icon=":material/calculate:", type="tertiary"
            ):
                public_calculator()
            if st.button("Try the assistant", icon=":material/auto_awesome:", type="tertiary"):
                preview()
            if st.button("Preview live scan", icon=":material/videocam:", type="tertiary"):
                preview_scan()
