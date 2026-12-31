"""Shared classroom controls. Only the database decides whether check-in is open."""

from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from src.database import classroom

IST = ZoneInfo("Asia/Kolkata")


def local_time(value):
    return (
        datetime.fromisoformat(value).astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
    )


def student_checkin(student_id, item):
    if not item:
        return
    if item["submitted"]:
        st.success("Checked in · Waiting for teacher review")
    elif not item["open"]:
        st.caption("Check-in closed. Your teacher can still confirm you during review.")
    else:
        st.caption(
            f"Check-in closes {local_time(item['closes_at'])}. Your teacher reviews each submission."
        )
        if st.button(
            "Mark present",
            key=f"checkin-{item['id']}",
            type="primary",
            icon=":material/how_to_reg:",
            width="stretch",
        ):
            try:
                classroom.submit_checkin(student_id, item["id"])
            except classroom.ClassroomError as exc:
                st.warning(str(exc))
                return
            except Exception:
                st.error("Couldn’t confirm your check-in. Refresh to see its status.")
                return
            st.rerun()


def clear_attendance():
    st.session_state.attendance_images = []
    st.session_state.voice_attendance_results = None
    st.session_state.pop("review_context", None)
    st.session_state.photo_widget_gen = st.session_state.get("photo_widget_gen", 0) + 1


def _change(action, *args, **kwargs):
    try:
        result = action(*args, **kwargs)
    except classroom.ClassroomError as exc:
        st.warning(str(exc))
        return
    except Exception:
        st.error(
            "Couldn’t confirm the change. Refresh the session before trying again."
        )
        return
    if result == "cancelled":
        clear_attendance()
    st.rerun()


@st.dialog("Cancel this session?")
def cancel_dialog(teacher_id, session_id):
    st.write(
        "This ends check-in and discards the pending review. No attendance will be saved."
    )
    keep, cancel = st.columns(2)
    if keep.button("Keep session", width="stretch"):
        st.rerun()
    if cancel.button(
        "Cancel session", type="primary", width="stretch", key="confirm-cancel"
    ):
        _change(classroom.close_session, teacher_id, session_id, cancel=True)


def teacher_session(teacher_id, subject_id, total):
    try:
        session = classroom.current_session(teacher_id, subject_id)
    except Exception:
        st.error("Couldn’t load check-ins. Refresh before taking attendance.")
        st.button("Refresh session")
        st.stop()

    with st.container(key="class-session", border=True):
        if not session:
            st.subheader("Student check-in")
            st.write(
                "Open a timed session for this subject. Students can mark themselves present while you take class photos."
            )
            duration, start = st.columns(2, vertical_alignment="bottom")
            minutes = duration.selectbox(
                "Check-in duration",
                [1, 5, 10, 15, 30, 45, 60],
                index=2,
                format_func=lambda n: f"{n} min",
            )
            if start.button(
                "Start session",
                type="primary",
                width="stretch",
                icon=":material/timer:",
                disabled=not total,
            ):
                _change(classroom.start_session, teacher_id, subject_id, minutes)
            if not total:
                st.caption("Enroll at least one student to start.")
            else:
                st.caption(
                    "For a class without student check-in, use the options below."
                )
            return None

        title = "Check-in open" if session["open"] else "Ready for review"
        st.subheader(f"{title} · {len(session['checkins'])} of {total} checked in")
        if session["open"]:
            st.caption(
                f"Closes {local_time(session['closes_at'])}. Close early to review the roster now."
            )
        else:
            st.caption(
                f"Started {local_time(session['opened_at'])}. Review with or without class photos."
            )
        if session["open"]:
            refresh, finish, cancel = st.columns(3, vertical_alignment="center")
            if finish.button("Close check-in", type="primary", width="stretch"):
                _change(classroom.close_session, teacher_id, session["id"])
        else:
            refresh, cancel = st.columns(2, vertical_alignment="center")
        refresh.button("Refresh", icon=":material/refresh:", width="stretch")
        if cancel.button("Cancel session", type="tertiary", width="stretch"):
            cancel_dialog(teacher_id, session["id"])
    return session
