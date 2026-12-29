import time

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
    predict_attendance,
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
            "Student sign in",
            "Allow camera access, then take a photo with just your face in the frame.",
        )
        photo_source = st.camera_input("Face photo", label_visibility="collapsed")
        if not photo_source:
            st.caption(
                "New here? Take your photo first. You can create a profile if we don’t find a match."
            )
            return

        img = np.array(Image.open(photo_source))
        with st.spinner("Checking your photo…"):
            detected, _, num_faces = predict_attendance(img)

        if num_faces == 0:
            st.warning(
                "No face found. Try again in brighter light and face the camera."
            )
        elif num_faces > 1:
            st.warning(
                "More than one face found. Retake the photo with only you in the frame."
            )
        elif detected:
            student_id = list(detected.keys())[0]
            all_students = get_all_students()
            student = next(
                (s for s in all_students if s["student_id"] == student_id), None
            )
            if student:
                st.session_state.is_logged_in = True
                st.session_state.user_role = "student"
                st.session_state.student_data = student
                st.toast(f"Welcome back, {student['name']}!")
                time.sleep(1)
                st.rerun()
            else:
                st.warning("Couldn’t load your profile. Please try again.")
        else:
            st.info(
                "No profile matched this photo. Retake it to try again or create a profile below."
            )
            register_student(img)


def register_student(img):
    st.header("Create your profile")
    new_name = st.text_input("Full name", placeholder="Your name")
    st.subheader("Voice sample (optional)")
    st.caption(
        "For voice attendance, record yourself saying “I’m present” followed by your name."
    )
    audio_data = None
    try:
        audio_data = st.audio_input("Record your voice", label_visibility="collapsed")
    except Exception:
        st.warning("The microphone is unavailable. You can still create your profile.")

    if st.button("Create profile", type="primary", width="stretch"):
        if not new_name:
            st.warning("Enter your name to continue.")
            return
        with st.spinner("Creating your profile…"):
            encoding = get_face_embeddings(img)
            if not encoding:
                st.error("Couldn’t read your face. Please retake your photo.")
                return
            face_emb = encoding[0].tolist()
            voice_emb = get_voice_embedding(audio_data.read()) if audio_data else None
            response_data = create_student(
                new_name, face_embedding=face_emb, voice_embedding=voice_emb
            )
            if response_data:
                train_classifier()
                st.session_state.is_logged_in = True
                st.session_state.user_role = "student"
                st.session_state.student_data = response_data[0]
                st.toast(f"Profile created. Welcome, {new_name}!")
                time.sleep(1)
                st.rerun()
            else:
                st.error("Couldn’t create your profile. Please try again.")
