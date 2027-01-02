from time import monotonic

import streamlit as st
from PIL import Image

from src import report_options
from src.analytics import saved_entries
from src.components import assistant, reports
from src.components.classroom import student_checkin
from src.components.dialog_enroll import enroll_dialog
from src.components.registration import student_profile
from src.components.subject_card import subject_card
from src.components.verification import student_verification
from src.database.classroom import student_sessions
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
from src.ui.base_layout import (
    auth_heading,
    dashboard_heading,
    dashboard_nav,
    empty_state,
)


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

    if st.session_state.get("check_notice"):
        st.info(st.session_state.pop("check_notice"))
    if flow := st.session_state.get("class_check"):
        try:
            active = student_sessions(student_id)
            subject_id = next(
                (sid for sid, item in active.items() if item["id"] == flow["session"]),
                None,
            )
            subject = next(
                (
                    row["subjects"]
                    for row in get_student_subjects(student_id)
                    if row["subjects"]["subject_id"] == subject_id
                ),
                None,
            )
        except Exception:
            st.warning(
                "Couldn’t refresh your class. Try again or ask for teacher review."
            )
            if st.button("Back to my subjects"):
                st.session_state.pop("class_check", None)
                st.rerun()
            return
        student_verification(student_id, subject, active.get(subject_id))
        return

    sections = {
        "subjects": ("Subjects", "menu_book"),
        "reports": ("Reports", "monitoring"),
        "calculator": ("Calculator", "calculate"),
    }
    if report_options.EXTENDED:
        sections["profile"] = ("Profile", "person")
    sections["assistant"] = ("Assistant", "auto_awesome")
    if st.session_state.get("current_student_tab") not in sections:
        st.session_state.current_student_tab = "subjects"
    tab = dashboard_nav("student", sections)
    if tab == "profile":
        student_profile(student)
        return
    if tab in ("calculator", "reports", "assistant"):
        try:
            logs = get_student_attendance(student_id)
            entries = saved_entries(logs, student=student)
        except Exception:
            st.error("Couldn’t load all of your attendance. Refresh and try again.")
            st.button("Reload attendance")
            return
        if len(entries) != len(logs):
            st.warning("Some older entries have no date or status and are excluded.")
        if tab == "assistant":
            assistant.dashboard(entries, teacher=False, account_id=student_id)
        elif tab == "calculator":
            reports.student_calculator(entries)
        else:
            reports.dashboard(
                entries,
                teacher=False,
                owner=f"Student · {student['name']} (#{student_id})",
            )
        return

    with st.container(
        horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"
    ):
        st.header("My subjects")
        if st.button("Join subject", type="primary", icon=":material/add:"):
            enroll_dialog()

    with st.spinner("Loading attendance…"):
        try:
            subjects = get_student_subjects(student_id)
            logs = get_student_attendance(student_id)
        except Exception:
            st.error("Couldn’t load your subjects and attendance. Please refresh.")
            st.button("Refresh")
            return

    if not subjects:
        empty_state(
            "No subjects yet",
            "Select Join subject and enter the code from your teacher.",
        )
        return

    st.button("Refresh sessions", icon=":material/refresh:")
    try:
        sessions = student_sessions(student_id)
    except Exception:
        st.warning("Couldn’t load check-ins. Select Refresh sessions to try again.")
        sessions = {}
    stats_map = {}
    for log in logs:
        if log.get("is_present") is None or not log.get("timestamp"):
            continue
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
            student_checkin(student_id, sessions.get(sid))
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
    st.session_state.pop("class_check", None)
    st.session_state.is_logged_in = True
    st.session_state.pop("teacher_data", None)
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
    if signup:
        register_with_photos(state)
    else:
        sign_in_with_photo(state)


def checked_roster():
    try:
        students = get_face_roster()
        index = FaceIndex(students)
    except Exception:
        st.error("Couldn’t load the student list. Please try again.")
        return None
    if index.invalid_ids:
        st.error("Some face profiles couldn’t be checked. Ask your teacher for help.")
        return None
    return students, index


def read_sample(photo, pose, previous):
    try:
        image = read_photo(photo)
    except (OSError, Image.DecompressionBombError, ValueError) as exc:
        raise ValueError("Use a readable photo of 25 megapixels or less.") from exc
    sample = scan_selfie(image)
    check_pose(pose, previous, sample)
    return sample


def retry_capture(state, message=None):
    # A new widget key clears a frozen preview or failed upload without discarding
    # accepted descriptors. Never let the old image auto-submit on the next run.
    state["attempt"] = state.get("attempt", 0) + 1
    state["notice"] = message
    st.rerun()


def register_with_photos(state):
    previous = state["samples"]
    total = len(POSES)
    # Older sessions may also have chin-up/down views after the same first three.
    if len(previous) > total:
        del previous[total:]
    step = len(previous)
    name = st.text_input("Full name", placeholder="Your name", key="face-name").strip()
    generation = st.session_state.get("face_generation", 0)
    if step == total:
        st.progress(1.0, text=f"All {total} photos accepted")
        finish_registration(name, previous, generation)
        return

    pose = POSES[step]
    st.progress(step / total, text=f"Photo {step + 1} of {total} · {step} accepted")
    if state.get("notice"):
        st.warning(state["notice"])
    st.markdown(f"**{GUIDANCE[pose]}**")
    if step == 0:
        st.caption(
            "Take the first photo with your camera. For the next two, you can use the camera or upload a photo."
        )
    key = f"signup-{generation}-{step}"
    source = "Camera"
    if step:
        source = st.radio(
            "Photo source",
            ["Camera", "Upload photo"],
            horizontal=True,
            key=f"signup-source-{generation}",
            label_visibility="collapsed",
        )
    widget_key = f"{key}-{state.get('attempt', 0)}"
    if source == "Camera":
        if step:
            st.caption("Camera stuck? Select Upload photo above. Your accepted photos will stay.")
        photo = st.camera_input(
            GUIDANCE[pose], key=f"photo-{widget_key}", label_visibility="collapsed"
        )
        if st.button("Restart camera", key=f"retry-{widget_key}", width="stretch"):
            retry_capture(state)
    else:
        photo = st.file_uploader(
            "Choose a photo of this pose",
            type=["jpg", "jpeg", "png", "webp"],
            key=f"file-{widget_key}",
            max_upload_size=15,
        )
        st.caption(
            "Choose one clear photo of yourself. The same face and pose checks apply."
        )
    if previous:
        if st.button(
            "Retake previous photo", key=f"back-{key}", width="stretch", type="tertiary"
        ):
            previous.pop()
            retry_capture(state)
        if st.button("Start over", type="tertiary", width="stretch"):
            reset_capture()
            st.rerun()
    if not photo:
        return
    if not name:
        st.warning("Enter your name to continue.")
        return

    with st.spinner(f"Checking photo {step + 1}…"):
        try:
            sample = read_sample(photo, pose, previous)
        except ValueError as exc:
            retry_capture(state, str(exc))
        if not previous:
            roster = checked_roster()
            if roster is None:
                return
            if roster[1].match(sample.vector).status != "unknown":
                retry_capture(
                    state,
                    "Possible existing profile. Try Sign in or ask your teacher for help.",
                )
        previous.append(sample)
        state.pop("notice", None)
        state["expires"] = monotonic() + 300
        st.rerun()


def finish_registration(name, samples, generation):
    with st.form(f"finish-signup-{generation}", enter_to_submit=False):
        st.caption(
            "Your photos create one face profile. The database does not store the photos."
        )
        with st.expander("Voice sample (optional)"):
            st.caption("For voice attendance, say “I’m present” followed by your name.")
            audio = st.audio_input(
                "Record your voice", key=f"signup-voice-{generation}"
            )
        submitted = st.form_submit_button(
            "Create account", type="primary", width="stretch"
        )
    if st.button("Start over", width="stretch"):
        reset_capture()
        st.rerun()
    if not submitted:
        return
    if not name:
        st.warning("Enter your name to continue.")
        return
    with st.spinner("Checking your profile…"):
        roster = checked_roster()
        if roster is None:
            return
        try:
            profile = enrollment_profile([s.vector for s in samples], roster[1])
        except ValueError as exc:
            st.warning(str(exc))
            return
        voice = get_voice_embedding(audio.getvalue()) if audio else None
        if audio and voice is None:
            st.warning(
                "Couldn’t process your voice sample. Record it again or remove it "
                "to continue without voice attendance. Your photos are still accepted."
            )
            return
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


def sign_in_with_photo(state):
    st.caption("Take one photo of just yourself to sign in.")
    if state.get("notice"):
        st.warning(state["notice"])
    generation = st.session_state.get("face_generation", 0)
    key = f"signin-{generation}-{state.get('attempt', 0)}"
    photo = st.camera_input(GUIDANCE["front"], key=f"photo-{key}")
    if st.button("Restart camera", key=f"retry-{key}", width="stretch"):
        retry_capture(state)
    if not photo:
        return

    with st.spinner("Checking your photo…"):
        try:
            sample = read_sample(photo, "front", [])
        except ValueError as exc:
            retry_capture(state, str(exc))
        roster = checked_roster()
        if roster is None:
            return
        students, index = roster
        result = index.match(sample.vector)
        if result.status == "unknown":
            retry_capture(
                state, "No profile matched. Retake your photo or select Sign up above."
            )
        if result.status != "matched":
            retry_capture(
                state, "The match is uncertain. Retake your photo in even light."
            )
        student = next(s for s in students if int(s["student_id"]) == result.student_id)
        start_student_session(student)
