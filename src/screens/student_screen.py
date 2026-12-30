import numpy as np
import streamlit as st
from PIL import Image

from src.components.dialog_enroll import enroll_dialog
from src.components.subject_card import subject_card
from src.database.db import (
    create_student,
    get_all_students,
    get_student_attendance,
    get_student_subjects,
    unenroll_student_to_subject,
)
from src.pipelines.face_pipeline import (
    get_face_embeddings,
    match_face_embeddings,
    train_classifier,
)
from src.pipelines.voice_pipeline import get_voice_embedding
from src.ui.base_layout import auth_heading, dashboard_heading, empty_state


@st.dialog("Leave this subject?")
def confirm_unenroll(student_id, subject):
    st.text(subject["name"])
    st.write("You’ll need the subject code or an invite to join again.")
    cancel, leave = st.columns(2)
    if cancel.button("Cancel", width="stretch"):
        st.rerun()
    if leave.button("Unenroll", type="primary", width="stretch", key="confirm-leave"):
        unenroll_student_to_subject(student_id, subject["subject_id"])
        st.toast("You’ve left the subject.")
        st.rerun()


def student_dashboard():
    student = st.session_state.student_data
    student_id = student["student_id"]
    dashboard_heading("Student", student["name"])

    with st.container(
        horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"
    ):
        st.header("My subjects")
        if st.button("Join subject", type="primary", icon=":material/add:"):
            enroll_dialog()

    with st.spinner("Loading attendance…"):
        subjects = get_student_subjects(student_id)
        logs = get_student_attendance(student_id)

    if not subjects:
        empty_state(
            "No subjects yet",
            "Select Join subject and enter the code from your teacher.",
        )
        return

    stats_map = {}
    for log in logs:
        stats = stats_map.setdefault(log["subject_id"], {"total": 0, "attended": 0})
        stats["total"] += 1
        if log.get("is_present"):
            stats["attended"] += 1

    for index, node in enumerate(subjects):
        if index % 2 == 0:
            cols = st.columns(2)
        subject = node["subjects"]
        sid = subject["subject_id"]
        with cols[index % 2], st.container(border=True, key=f"subject-{sid}"):
            subject_card(subject, stats_map.get(sid, {"total": 0, "attended": 0}))
            if st.button(
                "Unenroll",
                type="tertiary",
                icon=":material/logout:",
                key=f"unenroll_{sid}",
            ):
                confirm_unenroll(student_id, subject)


def student_screen():
    if "student_data" in st.session_state:
        with st.container(key="student-dashboard"):
            student_dashboard()
        return

    with st.container(key="student-auth", border=True):
        auth_heading(
            "Student portal",
            "Sign in with your face or sign up for a new student profile.",
        )
        mode = st.segmented_control(
            "Student access",
            ["Sign in", "Sign up"],
            label_visibility="collapsed",
            width="stretch",
            key="student-access",
        )
        if mode == "Sign in":
            sign_in_student()
        elif mode == "Sign up":
            register_student()


def check_photo(photo):
    if not photo:
        st.warning("Take a photo to continue.")
        return None, None

    with st.spinner("Checking your photo…"):
        with Image.open(photo) as image:
            embeddings = get_face_embeddings(np.array(image.convert("RGB")))
        if not embeddings:
            st.warning("No face found. Try again in brighter light and face the camera.")
            return None, None
        if len(embeddings) > 1:
            st.warning("Retake the photo with only you in the frame.")
            return None, None
        detected, _, _ = match_face_embeddings(embeddings)
        return embeddings[0], next(iter(detected), None)


def start_student_session(student):
    st.session_state.is_logged_in = True
    st.session_state.user_role = "student"
    st.session_state.student_data = student
    st.rerun()


def sign_in_student():
    photo = st.camera_input("Take a photo of yourself to sign in", key="signin-photo")
    if not photo:
        return

    embedding, student_id = check_photo(photo)
    if embedding is None:
        return
    if student_id is None:
        st.info("No profile matched. Retake your photo or select Sign up above.")
        return

    student = next(
        (s for s in get_all_students() if s["student_id"] == student_id), None
    )
    if student:
        start_student_session(student)
    else:
        st.warning("Couldn’t load your profile. Please try again.")


def register_student():
    with st.form("student-registration", border=False, enter_to_submit=False):
        name = st.text_input("Full name", placeholder="Your name").strip()
        photo = st.camera_input("Take a photo of just your face", key="signup-photo")
        with st.expander("Voice sample (optional)"):
            st.caption(
                "For voice attendance, say “I’m present” followed by your name."
            )
            audio = st.audio_input("Record your voice", label_visibility="collapsed")
        submitted = st.form_submit_button(
            "Create account", type="primary", width="stretch"
        )

    if not submitted:
        return
    if not name:
        st.warning("Enter your name to continue.")
        return

    embedding, student_id = check_photo(photo)
    if embedding is None:
        return
    if student_id is not None:
        st.warning("This face matches an existing profile. Select Sign in above.")
        return

    with st.spinner("Creating your profile…"):
        voice = get_voice_embedding(audio.getvalue()) if audio else None
        students = create_student(
            name, face_embedding=embedding.tolist(), voice_embedding=voice
        )
        if not students:
            st.error("Couldn’t create your profile. Please try again.")
            return
        train_classifier()
        start_student_session(students[0])
