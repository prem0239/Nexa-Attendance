import streamlit as st

from src.ui.base_layout import UI_DIR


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
                "Sign up or sign in with your face to join subjects and check attendance.",
            )
        with teacher:
            portal_card(
                "teacher",
                "Take attendance by photo or voice, manage subjects and review records.",
            )
