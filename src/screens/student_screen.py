import secrets
from time import monotonic

import streamlit as st
from PIL import Image

from src.components.dialog_enroll import enroll_dialog
from src.components.subject_card import subject_card
from src.database.db import (
    create_student,
    get_face_roster,
    get_student_attendance,
    get_student_subjects,
    unenroll_student_to_subject,
)
from src.pipelines.face_capture import GUIDANCE, POSES, check_pose
from src.pipelines.face_matching import FaceIndex, enrollment_profile
from src.pipelines.face_pipeline import read_photo, scan_selfie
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
        if mode:
            capture_student(mode)
        elif "face_steps" in st.session_state:
            reset_capture()


def start_student_session(student):
    reset_capture()
    st.session_state.is_logged_in = True
    st.session_state.user_role = "student"
    # Do not carry biometric descriptors into the dashboard session.
    st.session_state.student_data = {
        key: student[key] for key in ("student_id", "name")
    }
    st.rerun()


def reset_capture():
    st.session_state.pop("face_steps", None)
    st.session_state.face_generation = st.session_state.get("face_generation", 0) + 1


def capture_student(mode):
    signup = mode == "Sign up"
    state = st.session_state.get("face_steps")
    if state and (state["mode"] != mode or monotonic() > state["expires"]):
        if state["mode"] == mode and state["samples"]:
            st.info("Photo session expired. Please start again.")
        reset_capture()
    state = st.session_state.setdefault(
        "face_steps", {"mode": mode, "samples": [], "expires": float("inf")}
    )
    previous = state["samples"]
    step = len(previous)
    total = len(POSES) if signup else 2
    pose = POSES[step] if signup else state.get("challenge", "front")
    last = step == total - 1
    if signup:
        name = st.text_input(
            "Full name", placeholder="Your name", key="face-name"
        ).strip()
        st.caption(
            "Five views create one face profile. Camera photos are not saved to the database."
        )
    else:
        st.caption(
            "Take two photos of just yourself. Follow the prompt for each photo."
        )
    st.progress(step / total, text=f"Photo {step + 1} of {total}")
    key = f"{mode}-{st.session_state.get('face_generation', 0)}-{step}"
    with st.form(f"capture-{key}", enter_to_submit=False):
        photo = st.camera_input(GUIDANCE[pose], key=f"photo-{key}")
        audio = None
        if signup and last:
            with st.expander("Voice sample (optional)"):
                st.caption(
                    "For voice attendance, say “I’m present” followed by your name."
                )
                audio = st.audio_input("Record your voice", key=f"audio-{key}")
        label = ("Create account" if signup else "Sign in") if last else "Continue"
        submitted = st.form_submit_button(label, type="primary", width="stretch")
    if previous and st.button("Start over", width="stretch"):
        reset_capture()
        st.rerun()
    if not submitted:
        return
    if signup and not name:
        st.warning("Enter your name to continue.")
        return
    if not photo:
        st.warning("Take a photo to continue.")
        return

    with st.spinner("Checking your photo…"):
        try:
            image = read_photo(photo)
            sample = scan_selfie(image)
            check_pose(pose, previous, sample)
        except (OSError, Image.DecompressionBombError):
            st.warning("Couldn’t read the photo. Please take a new one.")
            return
        except ValueError as exc:
            st.warning(str(exc))
            return

        # Check duplicates at the start, then recheck all five samples together
        # against a fresh roster before inserting. Avoid three full-table reads.
        if signup and previous and not last:
            previous.append(sample)
            st.rerun()

        try:
            students = get_face_roster()
            index = FaceIndex(students)
        except Exception:
            st.error("Couldn’t load the student list. Please try again.")
            return
        if index.invalid_ids:
            st.error(
                "Some face profiles couldn’t be checked. Ask your teacher for help."
            )
            return

        result = index.match(sample.vector)
        if signup and result.status != "unknown":
            st.warning(
                "Possible existing profile. Try Sign in or ask your teacher for help."
            )
            return
        if not signup:
            if result.status == "unknown":
                st.info(
                    "No profile matched. Retake your photo or select Sign up above."
                )
                return
            if result.status != "matched" or (
                previous and result.student_id != state["id"]
            ):
                st.warning("The match is uncertain. Retake the photo in even light.")
                return
            if not previous:
                state["id"] = result.student_id
                state["challenge"] = secrets.choice(("tilt", "side"))

        if not last:
            if not previous:
                state["expires"] = monotonic() + (300 if signup else 90)
            previous.append(sample)
            st.rerun()

        if not signup:
            student = next(
                s for s in students if int(s["student_id"]) == result.student_id
            )
            start_student_session(student)
            return

        try:
            profile = enrollment_profile(
                [s.vector for s in previous] + [sample.vector], index
            )
        except ValueError as exc:
            st.warning(str(exc))
            return
        voice = get_voice_embedding(audio.getvalue()) if audio else None
        try:
            created = create_student(
                name, face_embedding=profile.tolist(), voice_embedding=voice
            )
        except Exception:
            created = None
        if not created:
            st.error(
                "Couldn’t confirm registration. Try Sign in before registering again."
            )
            return
        start_student_session(created[0])
