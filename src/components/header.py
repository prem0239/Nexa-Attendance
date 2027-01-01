from base64 import b64encode

import streamlit as st

from src import report_options
from src.components.verification import capture
from src.database.classroom import classroom_available
from src.database.db import reports_available
from src.ui.base_layout import MARK


@st.dialog("How it works")
def portal_guide():
    st.subheader("Students")
    st.write(
        "Choose Sign up to enter your name, take five guided photos and create your "
        "account. After the first photo, use Restart camera or Upload photo if the camera stalls. A voice sample is optional. If you already have a profile, "
        "choose Sign in and take one photo facing the camera."
    )
    st.write(
        "Choose Join subject and enter your teacher’s code in uppercase or lowercase. "
        "You can also paste the invitation link or scan the QR code. "
        "When your teacher starts a session, select Refresh sessions, then Mark present "
        "on the correct subject. For verified check-in, follow the camera prompts, then scan the "
        "rotating classroom QR. Some classes also require a one-time location check. "
        "Your teacher reviews each check-in before saving."
    )
    st.write(
        "Open Reports for your calendar, attendance trends and downloads. "
        "Use Calculator to see how many classes to attend or miss for your target."
    )
    if report_options.EXTENDED:
        st.write("Add your enrollment number in Profile before using a private registration code.")
    st.subheader("Teachers")
    st.write(
        "Sign in or create an account. Add a subject and share its code or "
        "QR link with your class. Select Start session and display the classroom QR. "
        "It changes every 30 seconds. The location check is optional and off by default. "
        "Use Close check-in to review students alongside optional class photos. "
        "Correct each status before saving. Use Records to correct a saved session. "
        "You can also take attendance directly with photos, voice or a manual roll call."
    )

    if report_options.EXTENDED:
        st.write("Use Subjects → Register from Excel for batch invitations. Mark late arrivals during review.")
    st.write("Open Reports for individual history, a shortage list and PDF, Excel and CSV downloads.")

    st.subheader("Attendance assistant")
    st.write(
        "Open Assistant in either portal to ask about saved attendance, compare weeks "
        "or plan for a target. Teachers can review patterns and prepare individual "
        "reminders. Nothing is sent automatically. Choose Try the assistant on the "
        "welcome page to practise with a fictional class."
    )

    if st.button("Check connection", icon=":material/wifi:"):
        try:
            available = classroom_available()
        except Exception:
            available = False
        if available:
            st.success("Student check-in and teacher review are connected.")
            capture("support", "classroom-device-support")
        else:
            st.warning("Classroom check-in is unavailable. Try again shortly.")
        try:
            reports_ready = reports_available()
        except Exception:
            reports_ready = False
        if reports_ready:
            st.success("Attendance reports are connected.")
        else:
            st.warning("Reports are unavailable. Try again shortly.")


def header(role):
    with st.container(
        key="topbar",
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="center",
    ):
        icon = b64encode(MARK.read_bytes()).decode("ascii")
        st.html(
            f'<div class="brand"><img alt="" src="data:image/svg+xml;base64,{icon}">'
            "<span>Nexa<strong>Attend</strong></span></div>",
            width="content",
        )
        if role is None:
            if st.button(
                "How it works", icon=":material/help_outline:", type="tertiary"
            ):
                portal_guide()
        elif f"{role}_data" in st.session_state:
            if st.button(
                "Sign out", icon=":material/logout:", shortcut="control+backspace"
            ):
                st.session_state.is_logged_in = False
                del st.session_state[f"{role}_data"]
                for key in list(st.session_state):
                    if key.startswith("assistant-"):
                        st.session_state.pop(key, None)
                for key in (
                    "face_steps",
                    "class_check",
                    "check_notice",
                    "display_qr",
                    "attendance_images",
                    "photo_subject",
                    "review_context",
                    "photo_widget_gen",
                    "current_teacher_tab",
                    "current_student_tab",
                    "voice_attendance_results",
                ):
                    st.session_state.pop(key, None)
                st.rerun()
        elif st.button(
            "Back", icon=":material/arrow_back:", shortcut="control+backspace"
        ):
            st.session_state.pop("face_steps", None)
            st.session_state.login_type = None
            st.session_state.pop("teacher_login_type", None)
            if "join_code" in st.query_params:
                del st.query_params["join_code"]
            st.rerun()
