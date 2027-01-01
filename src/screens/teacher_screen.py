import time

import streamlit as st

from src import report_options
from src.analytics import saved_entries
from src.components import assistant, reports
from src.components.classroom import clear_attendance, local_time, teacher_session
from src.components.dialog_add_photo import add_photos_dialog
from src.components.dialog_attendance_results import (
    attendance_result_dialog,
    correction_dialog,
)
from src.components.dialog_create_subject import create_subject_dialog
from src.components.dialog_share_subject import share_subject_dialog
from src.components.dialog_voice_attendance import voice_attendance_dialog
from src.components.live_classroom import clear_scan, scan_panel
from src.components.registration import register_class
from src.components.subject_card import subject_card
from src.database.db import (
    check_teacher_exists,
    create_teacher,
    get_attendance_for_teacher,
    get_face_roster,
    get_saved_roll,
    get_teacher_subjects,
    teacher_login,
)
from src.pipelines.photo_attendance import prepare_review
from src.ui.base_layout import (
    auth_heading,
    dashboard_heading,
    dashboard_nav,
    empty_state,
)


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
    # A full app rerun ends the previous camera dialog.
    clear_scan()
    dashboard_heading("Teacher", st.session_state.teacher_data["name"])
    active = dashboard_nav(
        "teacher",
        {
            "take_attendance": ("Attendance", "fact_check"),
            "manage_subjects": ("Subjects", "menu_book"),
            "attendance_records": ("Records", "history"),
            "reports": ("Reports", "monitoring"),
            "assistant": ("Assistant", "auto_awesome"),
        },
    )
    {
        "take_attendance": teacher_tab_take_attendance,
        "manage_subjects": teacher_tab_manage_subjects,
        "attendance_records": teacher_tab_attendance_records,
        "reports": teacher_reports,
        "assistant": lambda: teacher_reports(use_assistant=True),
    }[active]()


def teacher_reports(*, use_assistant=False):
    teacher = st.session_state.teacher_data
    teacher_id = teacher["teacher_id"]
    try:
        rows = get_attendance_for_teacher(teacher_id, details=True)
        entries = saved_entries(rows, teacher_id=teacher_id)
    except Exception:
        st.error("Couldn’t load complete attendance reports. Refresh and try again.")
        st.button("Reload reports")
        return
    if len(rows) != len(entries):
        st.warning("Some older entries have no date or status and are excluded.")
    if use_assistant:
        assistant.dashboard(entries, teacher=True, account_id=teacher_id)
        return
    reports.dashboard(entries, teacher=True, owner=f"Teacher · {teacher['name']}")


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
    if (
        st.session_state.setdefault("photo_subject", selected_subject_id)
        != selected_subject_id
    ):
        st.session_state.photo_subject = selected_subject_id
        clear_attendance()

    selected = next(s for s in subjects if s["subject_id"] == selected_subject_id)
    session = teacher_session(
        teacher_id, selected_subject_id, selected["total_students"]
    )
    context = (selected_subject_id, session["id"] if session else None)
    previous = st.session_state.get("review_context")
    if previous and previous != context and previous[1] is not None:
        clear_attendance()
    st.session_state.review_context = context
    can_review = not session or not session["open"]

    scan_panel(teacher_id, selected_subject_id, session, selected["total_students"])
    photos, voice = st.columns(2)
    with photos, st.container(key="photo-method", border=True):
        st.subheader("Class photos")
        st.write(
            "Add a full-class photo and closer views of the back rows. Students count once across photos."
        )
        images = st.session_state.attendance_images
        if images:
            gallery = st.columns(min(len(images), 3))
            for i, img in enumerate(images):
                cell = gallery[i % len(gallery)]
                cell.image(img, width="stretch", caption=f"Photo {i + 1}")
                if cell.button(
                    f"Remove photo {i + 1}",
                    key=f"remove-photo-{i}",
                    type="tertiary",
                    width="stretch",
                ):
                    images.pop(i)
                    st.rerun()

        if st.button(
            "Add more photos" if images else "Add photos",
            type="secondary" if images else "primary",
            icon=":material/add_a_photo:",
            width="stretch",
        ):
            add_photos_dialog()
        if images:
            if st.button(
                "Review with photos" if session else "Analyze photos",
                disabled=not can_review,
                type="primary",
                icon=":material/face:",
                width="stretch",
            ):
                analyze_photos(selected_subject_id, session)
            if st.button(
                "Clear photos",
                type="tertiary",
                icon=":material/delete:",
                width="stretch",
            ):
                clear_attendance()
                st.rerun()

    with voice, st.container(key="voice-method", border=True):
        st.subheader("Roll call")
        if session:
            st.write(
                "Confirm student check-ins and correct the roster without a photo."
            )
            if not can_review:
                st.caption("Close check-in or refresh after the deadline to review.")
        else:
            st.write(
                "Set attendance manually or record students who added a voice sample."
            )
        if st.button(
            "Review check-ins" if session else "Manual attendance",
            icon=":material/checklist:",
            width="stretch",
            disabled=not can_review,
        ):
            analyze_photos(selected_subject_id, session, manual=True)
        if not session and st.button(
            "Record voices", width="stretch", icon=":material/mic:"
        ):
            voice_attendance_dialog(selected_subject_id)
    st.caption("Review the results before saving attendance.")


def analyze_photos(selected_subject_id, session=None, *, manual=False):
    with st.spinner("Loading roster…" if manual else "Checking classroom photos…"):
        try:
            students = (
                get_face_roster(selected_subject_id, include_faces=False)
                if manual
                else get_face_roster(selected_subject_id)
            )
        except Exception:
            st.error("Couldn’t load the complete subject roster. Please try again.")
            return
        if not students:
            st.warning("No students are enrolled in this subject yet.")
            return
        try:
            rows, previews = prepare_review(
                students,
                [] if manual else st.session_state.attendance_images,
                session["checkins"] if session else (),
            )
        except (RuntimeError, ValueError):
            st.error(
                "Couldn’t process these photos. Try a smaller group or use roll call."
            )
            return
    attendance_result_dialog(
        rows, previews, selected_subject_id, session["id"] if session else None
    )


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
            if report_options.EXTENDED and st.button(
                "Register from Excel",
                key=f"batch-{subject['subject_id']}",
                icon=":material/table_view:",
                width="stretch",
            ):
                register_class(subject)


def teacher_tab_attendance_records():
    st.header("Attendance records")
    teacher_id = st.session_state.teacher_data["teacher_id"]
    try:
        records = get_attendance_for_teacher(teacher_id)
    except Exception:
        st.error("Couldn’t load all records. Please refresh.")
        st.button("Refresh records")
        return
    if not records:
        empty_state(
            "No records yet",
            "Saved attendance will appear here, with the newest class first.",
        )
        return

    # Older classes share a timestamp. All new classes have a stable session ID.
    groups = {}
    for row in sorted(records, key=lambda r: r.get("timestamp") or "", reverse=True):
        session_id = row.get("session_id")
        stamp = row.get("timestamp")
        key = (row["subject_id"], session_id or stamp)
        group = groups.setdefault(
            key,
            {
                "session": session_id,
                "subject": row["subject_id"],
                "name": row["subjects"]["name"],
                "code": row["subjects"]["subject_code"],
                "time": local_time(stamp) if stamp else "—",
                "total": 0,
                "present": 0,
                "late": 0,
            },
        )
        group["total"] += 1
        group["present"] += int(bool(row["is_present"]))
        group["late"] += int(bool(row.get("is_late")))
    st.dataframe(
        [
            {
                "Subject": g["name"],
                "Attended": f"{g['present']} of {g['total']}",
                **({"Late": g["late"]} if report_options.EXTENDED else {}),
                "Absent": g["total"] - g["present"],
                "Date and time": g["time"],
                "Code": g["code"],
            }
            for g in groups.values()
        ],
        width="stretch",
        hide_index=True,
    )

    sessions = {g["session"]: g for g in groups.values() if g["session"]}
    if not sessions:
        return

    def label(key):
        item = sessions[key]
        return f"{item['name']} · {item['code']} · {item['time']} · {key[:6]}"

    sid = st.selectbox("Saved session", list(sessions), format_func=label)
    if st.button("Correct attendance", icon=":material/edit:"):
        subject_id = sessions[sid]["subject"]
        try:
            saved = get_saved_roll(teacher_id, subject_id, sid)
            revisions = {r["attendance_sessions"]["revision"] for r in saved}
            if not saved or len(revisions) != 1:
                raise ValueError("Stale class")
            rows = [
                {
                    "ID": r["student_id"],
                    "Name": (r["students"] or {}).get("name", "—"),
                    "Status": "Late"
                    if r.get("is_late")
                    else "Present"
                    if r["is_present"]
                    else "Absent",
                    "Source": "Saved late"
                    if r.get("is_late")
                    else "Saved present"
                    if r["is_present"]
                    else "Saved absent",
                }
                for r in saved
            ]
        except Exception:
            st.error("Couldn’t load the saved class. Refresh Records and try again.")
            return
        correction_dialog(rows, subject_id, sid, revisions.pop(), label(sid))


def login_teacher(username, password):
    if not username or not password:
        return False

    teacher = teacher_login(username, password)

    if teacher:
        st.session_state.user_role = "teacher"
        st.session_state.pop("student_data", None)
        st.session_state.teacher_data = {
            key: teacher[key] for key in ("teacher_id", "name")
        }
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
