"""Ephemeral student verification and the teacher's rotating display."""

import math
import secrets
from pathlib import Path
from time import monotonic

import streamlit as st

from src.database import classroom
from src.database.db import get_face_roster
from src.pipelines.checkin import (
    ACTIONS,
    FACE_WINDOW,
    SCAN_WINDOW,
    challenge,
    location_fix,
    make_qr,
    read_code,
    verify_motion,
)

_capture = st.components.v2.component(
    "nexa_verified_camera",
    html="""
      <div class="prompt" role="status" aria-live="polite"></div>
      <video autoplay muted playsinline hidden></video>
      <div class="note" aria-live="polite"></div>
      <div class="buttons">
        <button class="capture" hidden>Scan QR</button>
        <button class="swap" hidden>Flip camera</button>
        <button class="start"></button>
      </div>
    """,
    css="""
      [hidden] {display:none !important}
      video {width:100%;max-height:40vh;object-fit:contain;background:#101e35;
             border-radius:15px;display:block}
      .prompt {text-align:center;font-weight:700;font-size:1.18rem;color:#12354f}
      .prompt:not(:empty), .note:not(:empty) {margin:0 0 .7rem}
      .note {text-align:center;color:#4e6178;font-size:.92rem;line-height:1.55}
      .buttons {display:flex;flex-wrap:wrap;gap:.45rem;margin-top:.4rem}
      button {font:inherit;font-weight:600;border:1px solid #c6d5e7;border-radius:.8rem;
              background:white;color:#15304a;min-height:46px;padding:.65rem .85rem;
              cursor:pointer;flex:auto}
      .capture, video[hidden] ~ .buttons .start {background:#076c64;color:white;border-color:#076c64}
      button:disabled {opacity:.65;cursor:wait}
    """,
    js=(Path(__file__).parents[1] / "ui" / "verification.js").read_text(),
)


def capture(mode, key, *, steps=(), location=False):
    result = _capture(
        key=key,
        data={
            "mode": mode,
            "prompts": [ACTIONS[a] for a in steps],
            "location": location,
        },
        on_capture_change=lambda: None,
    )
    return getattr(result, "capture", None)


@st.fragment(run_every=1)
def qr_display(teacher_id, session_id):
    state = st.session_state
    cache = state.get("display_qr")
    scope = (teacher_id, session_id)
    if not cache or cache["scope"] != scope or monotonic() >= cache["until"]:
        state.pop("display_qr", None)
        try:
            start = monotonic()
            response = classroom.display_code(teacher_id, session_id)
            if not response["open"]:
                st.rerun()
                return
            cache = {
                "scope": scope,
                "until": start + float(response["seconds"]),
                "image": make_qr(response["code"]),
            }
            state.display_qr = cache
        except Exception:
            state.display_qr = {"scope": scope, "until": monotonic() + 5, "image": None}
            st.warning("Couldn’t update the QR. Retrying in a few seconds.")
            return
    if cache["image"] is None:
        st.warning("Couldn’t update the QR. Retrying in a few seconds.")
        return
    left = math.ceil(cache["until"] - monotonic())
    if left < 1:
        st.caption("Updating QR…")
        return
    with st.container(horizontal_alignment="center"):
        st.image(cache["image"], width=300)
        st.caption(f"Valid for {left} seconds · Updates every 30 seconds")


def begin(student_id, item):
    st.session_state.class_check = {
        "student_id": student_id,
        "session": item["id"],
        "steps": challenge(),
        "key": secrets.token_hex(12),
        "until": monotonic() + FACE_WINDOW,
        "stage": "motion",
        "attempt": 0,
    }


def _leave(message=None):
    st.session_state.pop("class_check", None)
    if message:
        st.session_state.check_notice = message
    st.rerun()


def _retry(flow, message, *, restart=False):
    flow["attempt"] += 1
    if restart:
        flow["steps"] = challenge()
        flow["until"] = monotonic() + FACE_WINDOW
    flow["error"] = message
    st.rerun()


def student_verification(student_id, subject, item):
    """Never accept a client-supplied 'passed' flag or a different user/session."""
    flow = st.session_state.class_check
    if (
        flow["student_id"] != student_id
        or not item
        or flow["session"] != item["id"]
        or not item.get("verified")
        or not item["open"]
        or item["submitted"]
        or not subject
        or subject["subject_id"] != item["subject_id"]
    ):
        _leave("This check-in has ended or changed. Refresh your sessions.")
    if monotonic() >= flow["until"]:
        _leave("Verification expired. Choose Mark present to start again.")
    stage = flow["stage"]
    key = f"verify-{flow['key']}-{stage}-{flow['attempt']}"
    st.header("Verify attendance")
    st.text(f"{subject['name']} · {subject['subject_code']}")
    radius = item.get("radius_m")
    if radius:
        st.caption(
            f"This class requires a one-time location check within {radius} m. Your coordinates aren’t saved in attendance."
        )
    if flow.get("error"):
        st.warning(flow["error"])
    if stage == "motion":
        st.progress(0.5, text="1 of 2 · Live face check")
        st.write(
            "Keep only yourself in view. Follow four prompts for about eight seconds. The camera stops automatically."
        )
        st.caption(
            "Four frames are checked against your enrolled profile. They aren’t saved to the database."
        )
        with st.container(border=True):
            result = capture("motion", key, steps=flow["steps"])
    else:
        st.progress(1.0, text="2 of 2 · Scan the classroom QR")
        st.write(
            "Point your camera at the changing QR on the teacher’s screen. The subject invitation is a different code."
        )
        with st.container(border=True):
            result = capture("qr", key, location=bool(radius))
    if st.button("Back to my subjects", type="tertiary", width="stretch"):
        _leave()
    st.caption(
        "If you can’t complete a check, ask your teacher to confirm you during review."
    )
    if not isinstance(result, dict):
        return
    if stage == "motion":
        if flow["until"] - monotonic() > FACE_WINDOW - 6:
            _retry(
                flow, "Follow the on-screen prompts for the full check.", restart=True
            )
        with st.spinner("Verifying your face and movement…"):
            try:
                roster = get_face_roster(item["subject_id"])
                verify_motion(result.get("frames"), flow["steps"], student_id, roster)
            except ValueError as exc:
                _retry(flow, str(exc), restart=True)
            except Exception:
                _retry(
                    flow, "Couldn’t complete the check. Please try again.", restart=True
                )
        if monotonic() >= flow["until"]:
            _leave("Verification expired. Start again.")
        flow.update(stage="qr", until=monotonic() + SCAN_WINDOW, error=None)
        st.rerun()

    try:
        code = read_code(result)
        location = location_fix(result.get("location"), radius) if radius else None
        if flow["stage"] != "qr" or monotonic() >= flow["until"]:
            _leave("Verification expired. Start again.")
        classroom.submit_verified(student_id, item["id"], code, location)
    except classroom.ClassroomError as exc:
        if exc.code in {"closed", "denied", "unavailable"}:
            _leave(str(exc))
        _retry(flow, str(exc))
    except ValueError as exc:
        _retry(flow, str(exc))
    except Exception:
        _retry(
            flow,
            "Couldn’t confirm your check-in. Return to your subjects to check its status.",
        )
    _leave()
