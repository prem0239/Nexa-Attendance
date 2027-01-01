"""Teacher-controlled short live scans. A scan can only propose an editable roll."""

from functools import partial
from pathlib import Path
from time import monotonic
from uuid import uuid4

import streamlit as st

from src.components.dialog_attendance_results import review_editor
from src.components.reports import metrics, render_outlook
from src.database.db import get_face_roster
from src.pipelines.live_classroom import MAX_FRAMES, LiveScan
from src.report_files import csv_bytes

_CAMERA = st.components.v2.component(
    "nexa_live_classroom",
    html="""
      <video autoplay muted playsinline hidden></video>
      <p class="note" role="status" aria-live="polite"></p>
      <div class="buttons">
        <button class="start">Start camera</button>
        <button class="scan" hidden>Begin scan</button>
        <button class="flip" hidden>Flip camera</button>
        <button class="stop" hidden>Stop camera</button>
      </div>
    """,
    css="""
      [hidden]{display:none !important}
      video{width:100%;max-height:40vh;background:#10263d;object-fit:contain;border-radius:14px}
      .note{font:500 .94rem/1.5 system-ui;color:#39536d;text-align:center}
      .buttons{display:flex;gap:.5rem;flex-wrap:wrap}
      button{font:600 .94rem system-ui;min-height:44px;padding:.6rem 1rem;
        border:1px solid #cbd9e6;border-radius:.8rem;flex:auto;background:white;color:#193454;cursor:pointer}
      .start,.scan{background:#00786e;color:white;border-color:#00786e}
      .stop{color:#982e43} button:disabled{opacity:.6;cursor:wait}
    """,
    js=(Path(__file__).parents[1] / "ui" / "live_classroom.js").read_text(),
)


def clear_scan():
    st.session_state.pop("live_scan", None)


def _authorized(state, task):
    return (
        state.get("is_logged_in") is True
        and state.get("user_role") == "teacher"
        and state.get("teacher_data", {}).get("teacher_id") == task["owner"]
        and state.get("review_context") == (task["subject"], task["session"])
        and state.get("current_teacher_tab") == "take_attendance"
    )


def _active(token):
    state = st.session_state
    task = state.get("live_scan")
    if not task or task["token"] != token:
        return None
    if not _authorized(state, task) or monotonic() > task["until"]:
        clear_scan()
        return None
    return task


def _sample(token):
    # The trigger is transient. Never copy its pixels or a face descriptor to
    # the page, a cache, logs, or the attendance database.
    task = _active(token)
    if not task or task.get("rows") is not None or task["error"]:
        return
    payload = st.session_state.get(f"scan-{token}", {}).get("sample")
    if not isinstance(payload, dict) or payload.get("token") != token:
        return
    ack = task["scan"].stats["frames"]
    sequence = payload.get("sequence")
    if type(sequence) is not int or sequence != ack + 1 or ack >= MAX_FRAMES:
        return
    try:
        task["scan"].observe(payload.get("image"))
    except Exception:
        task["error"] = "Unable to process this frame. Restart the scan or use manual attendance."


def _start(teacher_id, subject_id, session):
    context = {
        "owner": teacher_id,
        "subject": subject_id,
        "session": session["id"] if session else None,
    }
    if not _authorized(st.session_state, context) or (session and session["open"]):
        st.warning("Close check-in and refresh the subject before scanning.")
        return
    try:
        roster = get_face_roster(subject_id)
    except Exception:
        st.error("Couldn’t load the full roster. Refresh the subject and try again.")
        return
    try:
        scan = LiveScan(roster, session["checkins"] if session else ())
    except (KeyError, ValueError, TypeError):
        st.warning("Check enrollment and face profiles or use manual attendance.")
        return
    token = uuid4().hex
    st.session_state.live_scan = {
        **context, "token": token, "until": monotonic() + 180,
        "scan": scan, "error": "", "save_id": context["session"] or str(uuid4()),
    }
    _dialog(token)


def scan_panel(teacher_id, subject_id, session, total):
    with st.container(key="live-classroom", border=True):
        st.subheader("Live classroom scan")
        st.write(
            "Use a short camera scan for one group. A student needs a clear match "
            "in two different frames before the app suggests Present."
        )
        if session and session["open"]:
            st.caption("Close check-in to include the pending student check-ins.")
        if st.button("Live video", icon=":material/videocam:", width="stretch",
                     disabled=not total or bool(session and session["open"])):
            _start(teacher_id, subject_id, session)


def _review(token):
    task = _active(token)
    if task and task.get("scan") and task["scan"].stats["frames"] and not task["error"]:
        task["rows"] = task.pop("scan").rows()
        # Editing can take longer than capturing a class. Use the same save
        # token for retries. The server rechecks ownership and the full roster.
        task["until"] = monotonic() + 1800


def _summary(stats, history):
    n = stats["frames"]
    if n == MAX_FRAMES:
        st.subheader("Scan complete")
    st.progress(n / MAX_FRAMES, text=f"{n} of {MAX_FRAMES} frames checked")
    metrics([
        ("Suggested", stats["confirmed"]), ("Needs review", stats["unresolved"]),
        ("Seen once", stats["single"]), ("Enrolled", stats["roster"]),
    ])
    if not n:
        return
    if stats["unique"] < n:
        st.caption("Identical frames did not add evidence. Move the camera slightly.")
    if not stats["detections"]:
        st.info("No faces found. Check the lighting or move closer.")
    elif stats["single"]:
        st.caption(
            "Verify students seen only once when reviewing the roll."
            if n == MAX_FRAMES else "Hold still for another view of students seen only once."
        )
    st.caption(
        f"{stats['detections']} face detections · {stats['unclear']} unclear or ambiguous · "
        f"{stats['unknown']} unknown. Detections include repeats across frames."
    )
    with st.expander("Frame details"):
        st.dataframe(history, hide_index=True, width="stretch")
        st.download_button("Download scan counts", csv_bytes(history),
                           file_name="nexa-scan-counts.csv", mime="text/csv",
                           on_click="ignore", icon=":material/download:")


@st.dialog("Live classroom scan", width="large", on_dismiss=clear_scan)
def _dialog(token):
    task = _active(token)
    if not task:
        st.warning("This scan has expired. Close this window and start a new scan.")
        return
    if "rows" in task:
        st.subheader("Review live attendance")
        st.write(
            "Check each suggestion against the class. A single sighting, an unclear "
            "face or a check-in alone still needs your decision."
        )
        review_editor(
            task["rows"], task["subject"], task["save_id"],
            mode="timed" if task["session"] else "single",
            discard="Discard scan", on_discard=clear_scan,
        )
        return
    st.caption(
        "Use only with everyone's permission. Start camera opens a preview. Begin scan "
        "sends up to six images to NexaAttend for matching against this subject. "
        "No audio or video recording. Use manual attendance for anyone who opts out."
    )
    scan = task["scan"]
    stats = scan.stats
    if task["error"]:
        st.warning(task["error"])
    elif stats["frames"] < MAX_FRAMES:
        _CAMERA(
            key=f"scan-{token}",
            data={"token": token, "ack": stats["frames"], "limit": MAX_FRAMES,
                  "done": False, "error": ""},
            on_sample_change=partial(_sample, token),
        )
    _summary(stats, scan.history)
    review, cancel = st.columns(2)
    review.button("Review roster", type="primary", width="stretch",
                  disabled=not stats["frames"] or bool(task["error"]),
                  on_click=_review, args=(token,))
    if cancel.button("Discard scan", width="stretch"):
        clear_scan()
        st.rerun()


# Fictional aggregate counts, entirely separate from the camera and database.
_DEMO = [
    (12, 0, 0, 0, 12), (15, 1, 0, 10, 6), (16, 1, 1, 15, 4),
    (14, 0, 1, 17, 3), (18, 1, 0, 19, 3), (17, 1, 0, 20, 2),
]


@st.dialog("Live scan preview", width="large")
def preview_scan():
    st.caption("Fictional class of 24 · Simulated results · No camera or account needed")
    n = MAX_FRAMES if st.button("Show all six frames", icon=":material/fast_forward:") else 2
    history = []
    previous = 0
    for frame, (detections, unclear, unknown, total, single) in enumerate(_DEMO[:n], 1):
        history.append({
            "Frame": frame, "Detections": detections, "Unclear": unclear,
            "Unknown": unknown, "New suggestions": total - previous,
            "Total suggestions": total, "Unresolved": 24 - total, "Repeated frame": False,
        })
        previous = total
    stats = {
        "frames": n, "unique": n, "roster": 24, "confirmed": previous,
        "unresolved": 24 - previous, "single": single,
        "detections": sum(row["Detections"] for row in history),
        "unclear": sum(row["Unclear"] for row in history),
        "unknown": sum(row["Unknown"] for row in history),
    }
    _summary(stats, history)
    if n == MAX_FRAMES:
        st.caption("Only a signed-in teacher can review and save a real class.")
        render_outlook([count / 24 for count in (17, 20, 18, 21, 20, 19, 21, 22, 21, 18, 20, 22)])
