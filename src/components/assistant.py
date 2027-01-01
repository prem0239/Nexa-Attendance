"""Read-only attendance assistant shared by both portals and a fictional preview."""

from datetime import datetime, timedelta
from functools import partial
from html import escape

import streamlit as st

from src.analytics import IST, Entry, totals
from src.attendance_agent import run_agent, subject_label
from src.components.reports import metrics
from src.report_files import csv_bytes
from src.ui.base_layout import empty_state


def _sample(teacher):
    # This example is generated independently of every database and login.
    start = datetime(2026, 12, 7, 10, tzinfo=IST)
    roster = [(1, "Mira", "PPLPAPPAPA")]
    if teacher:
        roster.append((2, "Arun", "PPAPPLPLPL"))
    statuses = {"A": "Absent", "P": "Present", "L": "Late"}
    return [
        Entry(start + timedelta(days=i), 1, "Database Systems", str(i),
              sid, name, "", statuses[marks[i]])
        for i in reversed(range(10))
        for sid, name, marks in roster
    ]


@st.dialog("Attendance assistant", width="large")
def preview():
    st.caption("Fictional class · Database Systems · Try both roles without signing in.")
    role = st.radio("Preview as", ["Student", "Teacher"], horizontal=True,
                    key="assistant-demo-role")
    teacher = role == "Teacher"
    _workspace(_sample(teacher), teacher, f"assistant-demo-{role}", 75)


def dashboard(entries, *, teacher, account_id):
    st.header("Attendance assistant")
    if not entries:
        empty_state(
            "No saved attendance yet",
            "Ask about a class once the teacher has reviewed and saved attendance.",
        )
        st.button("Refresh attendance", icon=":material/refresh:")
        return

    st.caption(
        "Choose the records to use below. Ask in English without names or codes. "
        "Answers use saved decisions only. Late counts as attended."
    )
    role = "teacher" if teacher else "student"
    key = f"assistant-{role}-{account_id}"
    subjects = {e.subject_id: subject_label(e) for e in entries}
    options = {None: "All subjects", **dict(sorted(subjects.items(), key=lambda s: s[1]))}
    course, dates, goal = st.columns([2.2, 2.5, 1])
    sid = course.selectbox("Subject", list(options), format_func=options.get, key=f"{key}-subject")
    first, last = entries[-1].day, entries[0].day
    period = dates.date_input(
        "Date range", (first, last), min_value=first, max_value=last,
        format="DD/MM/YYYY", key=f"{key}-dates",
    )
    target = goal.number_input("Target (%)", 1, 100, 75, key=f"{key}-target")
    if not period or len(period) != 2:
        st.info("Choose both dates to continue.")
        return
    selected = [
        e for e in entries if (sid is None or e.subject_id == sid)
        and period[0] <= e.day <= period[1]
    ]
    if not selected:
        st.info("No saved classes match these filters.")
        return
    individual = None
    if teacher:
        people = {e.student_id: e.student_label for e in selected}
        choices = {None: "All students", **dict(sorted(people.items(), key=lambda p: p[1]))}
        individual = st.selectbox(
            "Student", list(choices), format_func=choices.get, key=f"{key}-student-{sid}"
        )
        if individual is not None:
            selected = [e for e in selected if e.student_id == individual]
    # Do not carry typed target overrides or draft requests into another
    # scope. A tab switch also drops the previous widget selection.
    scope = (sid, tuple(period), individual, target)
    if st.session_state.get(f"{key}-scope") != scope:
        st.session_state.pop(f"{key}-last", None)
        st.session_state.pop(f"{key}-draft", None)
        st.session_state[f"{key}-scope"] = scope
    _workspace(selected, teacher, key, target)
    st.button("Refresh attendance", icon=":material/refresh:")


def _workspace(entries, teacher, key, target):
    stats = totals(entries)
    metrics([
        ("Attendance", stats["Rate"]),
        ("Attended", f"{stats['Attended']} / {stats['Records']}"),
        ("Late", stats["Late"]),
        ("Default target", f"{target}%"),
    ])
    if teacher:
        st.caption("Attended counts individual decisions across the selected students.")
    actions = ["Attendance overview", "Weekly trend"]
    if teacher:
        actions.extend(["Who is below target?", "Review patterns", "Draft reminders"])
        hint = "Who is below 80%?"
    else:
        actions.extend(["How many classes do I need?", "What if I miss 2 classes?"])
        hint = "What if I attend the next 3 classes?"
    with st.container(key="assistant-prompts", border=True):
        with st.form(f"{key}-ask", clear_on_submit=True, border=False):
            with st.container(horizontal=True, vertical_alignment="bottom"):
                prompt = st.text_input(
                    "Ask a question", placeholder=hint, max_chars=240,
                    key=f"{key}-question",
                )
                submitted = st.form_submit_button("Ask", type="primary")
        with st.container(horizontal=True, gap="small"):
            for action in actions:
                if st.button(action, key=f"{key}-{action}"):
                    st.session_state[f"{key}-last"] = action
        st.caption("A target in the question applies to that answer only. No records are changed or messages sent.")
    if submitted:
        st.session_state[f"{key}-last"] = prompt.strip()
    # Keep just the request within this account's session. Recalculate from
    # validated rows on every run, including after a filter or data change.
    question = st.session_state.get(f"{key}-last", actions[0])
    result = run_agent(entries, teacher=teacher, question=question, target=target)
    with st.container(key="assistant-result", border=True):
        if question and question not in actions:
            st.html(f'<div class="asked">{escape(question)}</div>')
        st.subheader(result.title)
        st.html(f"<p>{escape(result.message)}</p>")
        if result.follow_up:
            st.button(
                f"Next · {result.follow_up}",
                icon=":material/arrow_forward:",
                on_click=_follow_up,
                args=(key, result.follow_up),
            )
        if teacher and result.drafts:
            # Streamlit persists keyed selections. Never bind a private draft
            # to a row offset that may now belong to a different student.
            drafts = {
                f"{r['Student']} · {r['Subject']}": draft
                for r, draft in zip(result.rows, result.drafts, strict=True)
            }
            field = f"{key}-draft"
            missing = field in st.session_state and st.session_state[field] not in drafts
            if missing:
                st.session_state[field] = None
            recipient = st.selectbox(
                "Preview draft", list(drafts),
                index=0 if len(drafts) == 1 and not missing else None,
                placeholder="Choose a recipient", key=field,
            )
            if recipient in drafts:
                st.code(drafts[recipient], language=None, wrap_lines=True)
                st.caption("Check the figures and recipient before sharing a draft privately.")
        if result.rows:
            st.dataframe(result.rows, hide_index=True, width="stretch")
            if "Needed" in result.rows[0]:
                st.caption("Needed counts consecutive classes to reach the target in each subject.")
            st.download_button(
                "Download answer", partial(csv_bytes, result.rows),
                file_name="nexa-attendance-answer.csv", mime="text/csv",
                icon=":material/download:", on_click="ignore",
            )
        if result.steps:
            with st.expander("How this was calculated"):
                for step in result.steps:
                    st.write(step)


def _follow_up(key, action):
    st.session_state[f"{key}-last"] = action
