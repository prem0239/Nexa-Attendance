import time
from datetime import datetime

import numpy as np
import pandas as pd
import streamlit as st

from src.components.dialog_add_photo import add_photos_dialog
from src.components.dialog_attendance_results import attendance_result_dialog
from src.components.dialog_create_subject import create_subject_dialog
from src.components.dialog_share_subject import share_subject_dialog
from src.components.dialog_voice_attendance import voice_attendance_dialog
from src.components.subject_card import subject_card
from src.database.config import supabase
from src.database.db import (
    check_teacher_exists,
    create_teacher,
    get_attendance_for_teacher,
    get_teacher_subjects,
    teacher_login,
)
from src.pipelines.face_pipeline import predict_attendance
from src.ui.base_layout import auth_heading, dashboard_heading, empty_state


def teacher_screen():
    if "teacher_data" in st.session_state:
        with st.container(key="teacher-dashboard"):
            teacher_dashboard()
        return

    with st.container(key="teacher-auth", border=True):
        if st.session_state.get("teacher_login_type") == "register":
            teacher_screen_register()
        else:
            teacher_screen_login()


def teacher_dashboard():
    dashboard_heading("Teacher", st.session_state.teacher_data["name"])
    sections = {
        "take_attendance": (
            "Attendance",
            ":material/fact_check:",
            teacher_tab_take_attendance,
        ),
        "manage_subjects": (
            "Subjects",
            ":material/menu_book:",
            teacher_tab_manage_subjects,
        ),
        "attendance_records": (
            "Records",
            ":material/history:",
            teacher_tab_attendance_records,
        ),
    }
    active = st.session_state.setdefault("current_teacher_tab", "take_attendance")
    with st.container(key="teacher-nav"):
        for column, (tab, (label, icon, _)) in zip(st.columns(3), sections.items()):
            if column.button(
                label,
                icon=icon,
                width="stretch",
                type="primary" if active == tab else "tertiary",
            ):
                st.session_state.current_teacher_tab = tab
                st.rerun()

    sections[active][2]()


def teacher_tab_take_attendance():
    teacher_id = st.session_state.teacher_data["teacher_id"]
    st.session_state.setdefault("attendance_images", [])
    subjects = get_teacher_subjects(teacher_id)
    if not subjects:
        empty_state(
            "Create your first subject",
            "Share its code with your students so they can enroll before you take attendance.",
        )
        if st.button("Create subject", type="primary", icon=":material/add:"):
            create_subject_dialog(teacher_id)
        return

    st.header("Take attendance")
    subject_options = {
        f"{s['name']} - {s['subject_code']}": s["subject_id"] for s in subjects
    }
    selected_label = st.selectbox("Subject", list(subject_options))
    selected_subject_id = subject_options[selected_label]

    photos, voice = st.columns(2)
    with photos, st.container(key="photo-method", border=True):
        st.subheader("Class photos")
        st.write("Take a photo or upload several to include everyone in the room.")
        images = st.session_state.attendance_images
        if images:
            gallery = st.columns(min(len(images), 3))
            for i, img in enumerate(images):
                gallery[i % len(gallery)].image(
                    img, width="stretch", caption=f"Photo {i + 1}"
                )

        if st.button(
            "Add more photos" if images else "Add photos",
            type="secondary" if images else "primary",
            icon=":material/add_a_photo:",
            width="stretch",
        ):
            add_photos_dialog()
        if images:
            if st.button(
                "Analyze photos",
                type="primary",
                icon=":material/face:",
                width="stretch",
            ):
                analyze_photos(selected_subject_id)
            if st.button(
                "Clear photos",
                type="tertiary",
                icon=":material/delete:",
                width="stretch",
            ):
                st.session_state.attendance_images = []
                st.rerun()

    with voice, st.container(key="voice-method", border=True):
        st.subheader("Voice attendance")
        st.write(
            "Record a roll call for students who added a voice sample to their profile."
        )
        if st.button("Record voices", width="stretch", icon=":material/mic:"):
            voice_attendance_dialog(selected_subject_id)
    st.caption("Review the results before saving attendance.")


def analyze_photos(selected_subject_id):
    with st.spinner("Checking classroom photos…"):
        all_detected_ids = {}

        for idx, img in enumerate(st.session_state.attendance_images):
            img_np = np.array(img.convert("RGB"))

            detected, _, _ = predict_attendance(img_np)

            if detected:
                for sid in detected.keys():
                    student_id = int(sid)

                    all_detected_ids.setdefault(student_id, []).append(
                        f"Photo {idx + 1}"
                    )
        enrolled_res = (
            supabase.table("subject_students")
            .select("*, students(*)")
            .eq("subject_id", selected_subject_id)
            .execute()
        )
        enrolled_students = enrolled_res.data

        if not enrolled_students:
            st.warning("No students are enrolled in this subject yet.")
        else:
            results, attendance_to_log = [], []

            current_timestamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

            for node in enrolled_students:
                student = node["students"]
                sources = all_detected_ids.get(int(student["student_id"]), [])
                is_present = len(sources) > 0

                results.append(
                    {
                        "Name": student["name"],
                        "ID": student["student_id"],
                        "Source": ", ".join(sources) if is_present else "—",
                        "Status": "✅ Present" if is_present else "❌ Absent",
                    }
                )

                attendance_to_log.append(
                    {
                        "student_id": student["student_id"],
                        "subject_id": selected_subject_id,
                        "timestamp": current_timestamp,
                        "is_present": bool(is_present),
                    }
                )

            attendance_result_dialog(pd.DataFrame(results), attendance_to_log)


def teacher_tab_manage_subjects():
    teacher_id = st.session_state.teacher_data["teacher_id"]
    with st.container(
        horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"
    ):
        st.header("My subjects")
        if st.button("Create subject", type="primary", icon=":material/add:"):
            create_subject_dialog(teacher_id)

    subjects = get_teacher_subjects(teacher_id)
    if not subjects:
        empty_state(
            "No subjects yet",
            "Create a subject to get a code and QR link for your class.",
        )
        return
    for index, subject in enumerate(subjects):
        if index % 2 == 0:
            columns = st.columns(2)
        with (
            columns[index % 2],
            st.container(border=True, key=f"subject-{subject['subject_id']}"),
        ):
            subject_card(subject)
            if st.button(
                "Share subject",
                key=f"share_{subject['subject_id']}",
                icon=":material/qr_code:",
                width="stretch",
            ):
                share_subject_dialog(subject["name"], subject["subject_code"])


def teacher_tab_attendance_records():
    st.header("Attendance records")
    teacher_id = st.session_state.teacher_data["teacher_id"]
    records = get_attendance_for_teacher(teacher_id)
    if not records:
        empty_state(
            "No records yet",
            "Saved attendance will appear here, with the newest class first.",
        )
        return

    data = []

    for r in records:
        ts = r.get("timestamp")

        data.append(
            {
                "ts_group": ts.split(".")[0] if ts else None,
                "Time": datetime.fromisoformat(ts).strftime("%d %b %Y, %I:%M %p")
                if ts
                else "—",
                "Subject": r["subjects"]["name"],
                "Subject Code": r["subjects"]["subject_code"],
                "is_present": bool(r.get("is_present", False)),
            }
        )

    df = pd.DataFrame(data)

    summary = (
        df.groupby(["ts_group", "Time", "Subject", "Subject Code"])
        .agg(Present_Count=("is_present", "sum"), Total_Count=("is_present", "count"))
        .reset_index()
    )

    summary["Present"] = (
        summary["Present_Count"].astype(str)
        + " of "
        + summary["Total_Count"].astype(str)
    )
    display_df = summary.sort_values(by="ts_group", ascending=False)[
        ["Subject", "Present", "Time", "Subject Code"]
    ]
    st.dataframe(
        display_df,
        width="stretch",
        hide_index=True,
        column_config={"Subject Code": "Code", "Time": "Date and time"},
    )


def login_teacher(username, password):
    if not username or not password:
        return False

    teacher = teacher_login(username, password)

    if teacher:
        st.session_state.user_role = "teacher"
        st.session_state.teacher_data = teacher
        st.session_state.is_logged_in = True
        return True

    return False


def teacher_screen_login():
    auth_heading("Teacher sign in", "Access your subjects and attendance records.")
    with st.form("teacher-login", border=False):
        username = st.text_input("Username", placeholder="Enter your username")
        password = st.text_input(
            "Password", type="password", placeholder="Enter your password"
        )
        submitted = st.form_submit_button(
            "Sign in", type="primary", width="stretch", shortcut="control+enter"
        )
    if submitted:
        if login_teacher(username, password):
            st.toast("Welcome back!")
            time.sleep(1)
            st.rerun()
        else:
            st.error("Check your username and password and try again.")

    if st.button("Create a teacher account", width="stretch", type="tertiary"):
        st.session_state.teacher_login_type = "register"
        st.rerun()


def register_teacher(
    teacher_username, teacher_name, teacher_pass, teacher_pass_confirm
):
    if not teacher_username or not teacher_name or not teacher_pass:
        return False, "Please complete all fields."
    if check_teacher_exists(teacher_username):
        return False, "That username is already taken. Try another one."
    if teacher_pass != teacher_pass_confirm:
        return False, "The passwords don’t match."

    try:
        create_teacher(teacher_username, teacher_pass, teacher_name)
        return True, "Account created. Sign in to continue."
    except Exception:
        return False, "Couldn’t create your account. Please try again."


def teacher_screen_register():
    auth_heading(
        "Create a teacher account", "Choose the username you’ll use to sign in."
    )
    with st.form("teacher-registration", border=False):
        teacher_name = st.text_input("Full name", placeholder="Your name")
        username = st.text_input("Username", placeholder="Choose a username")
        password = st.text_input(
            "Password", type="password", placeholder="Create a password"
        )
        confirm = st.text_input(
            "Confirm password", type="password", placeholder="Repeat your password"
        )
        submitted = st.form_submit_button(
            "Create account", type="primary", width="stretch", shortcut="control+enter"
        )

    if submitted:
        success, message = register_teacher(username, teacher_name, password, confirm)
        if success:
            st.success(message)
            time.sleep(2)
            st.session_state.teacher_login_type = "login"
            st.rerun()
        else:
            st.error(message)

    if st.button("Already have an account? Sign in", type="tertiary", width="stretch"):
        st.session_state.teacher_login_type = "login"
        st.rerun()
