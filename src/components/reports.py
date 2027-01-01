"""Student planning and teacher reports. These views never write attendance."""

from calendar import Calendar
from collections import Counter
from functools import partial
from html import escape

import pandas as pd
import streamlit as st

from src import report_options
from src.outlook import MIN_CLASSES, class_rates, outlook
from src.analytics import (
    group_by,
    history,
    percentage,
    periods,
    plan,
    subject_totals,
    summaries,
    totals,
)
from src.report_files import XLSX, csv_bytes, pdf_bytes, workbook
from src.ui.base_layout import empty_state


def metrics(items):
    parts = "".join(
        f"<div><span>{escape(label)}</span><b>{escape(str(value))}</b></div>"
        for label, value in items
    )
    st.html(f'<div class="report-metrics">{parts}</div>')


def _subjects(entries):
    return dict(
        sorted({e.subject_id: e.subject for e in entries}.items(), key=lambda p: p[1])
    )


def _target(key):
    return st.number_input("Target (%)", min_value=1, max_value=100, value=75, key=key)


def _amount(n):
    return f"{n} class" if n == 1 else f"{n} classes"


def calculator(entries=()):
    if entries:
        st.header("Attendance calculator")
        st.caption(
            "Use your saved classes or enter a practice scenario. Your records stay unchanged."
        )
    else:
        st.caption(
            "Enter your class totals to try different targets. This calculator does not save your numbers."
        )
    options = {None: "All subjects", **_subjects(entries)} if entries else {}
    options["manual"] = "Enter totals"
    sid = "manual"
    if entries:
        source, goal = st.columns([3, 1])
        sid = source.selectbox(
            "Calculate for", list(options), format_func=options.get, key="plan-subject"
        )
        with goal:
            target = _target("plan-target")
    else:
        target = _target("plan-target")
    if sid == "manual":
        a, b = st.columns(2)
        total = a.number_input("Classes held", 0, 100000, 0)
        attended = b.number_input("Classes attended", 0, 100000, 0)
        if attended > total:
            st.warning("Classes attended can’t exceed classes held.")
            return
    else:
        subset = [e for e in entries if sid is None or e.subject_id == sid]
        total, attended = len(subset), sum(e.attended for e in subset)
    forecast = plan(attended, total, target)
    metrics(
        [
            ("Attendance", percentage(attended, total)),
            ("Attended", f"{attended} / {total}"),
            (
                "Needed in a row",
                forecast.needed if forecast.needed is not None else "—",
            ),
            ("Can miss now", forecast.allowed),
        ]
    )
    if not total:
        st.info("No classes yet. Attend the first class to start at 100%.")
    elif forecast.needed is None:
        st.warning(
            "You’ve already missed a class. Future attendance can approach 100% but can’t reach it in this period."
        )
    elif not forecast.meets:
        n = forecast.needed
        st.info(
            f"Attend the next **{_amount(n)}** in a row to reach {target}%. You’ll have attended {attended + n} of {total + n}."
        )
    elif forecast.allowed:
        st.success(
            f"You meet your target. You can miss up to **{_amount(forecast.allowed)}** now and stay at or above {target}%."
        )
    else:
        st.success(
            f"You meet your target. Missing the next class would put you below {target}%."
        )
    with st.container(key="forecast", border=True):
        st.subheader("What if I miss a class?")
        later, skip = st.columns(2)
        future = later.number_input("Upcoming classes", 1, 10000, 10)
        missed = skip.number_input("Classes I’ll miss", 0, 10000, 0)
        if missed > future:
            st.warning("Choose no more absences than upcoming classes.")
            return
        num, den = attended + future - missed, total + future
        after = plan(num, den, target)
        note = "Meets target" if after.meets else "Below target"
        st.progress(
            num / den,
            text=f"Projected attendance · {percentage(num, den)} · {num} of {den} · {note}",
        )
        st.caption(
            "This estimate assumes you attend every other upcoming class. Check your college’s attendance rules."
        )


@st.fragment
def student_calculator(entries):
    if not entries:
        st.header("Attendance calculator")
    calculator(entries)


def _trend(data, scale, target):
    frame = pd.DataFrame(data)
    frame["Percent"] = frame["Attended"] * 100 / frame["Records"]
    x = {
        "field": "Period",
        "type": "ordinal",
        "axis": {
            "title": None,
            "labelAngle": -32,
            "labelOverlap": True,
            "labelLimit": 110,
            "grid": False,
        },
    }
    y = {
        "field": "Percent",
        "type": "quantitative",
        "scale": {"domain": [0, 100]},
        "axis": {
            "title": None,
            "values": [0, 25, 50, 75, 100],
            "labelExpr": "datum.value + '%'",
        },
    }
    tooltip = [
        {"field": f, "type": "nominal"}
        for f in ("Period", "Rate", "Attended", "Absent", "Late")
        if f != "Late" or report_options.EXTENDED
    ]
    st.vega_lite_chart(
        frame,
        {
            "layer": [
                {
                    "mark": {
                        "type": "bar",
                        "cornerRadiusTopLeft": 3,
                        "cornerRadiusTopRight": 3,
                        "size": min(35, max(1, 525 // len(data))),
                    },
                    "encoding": {
                        "x": x,
                        "y": y,
                        "tooltip": tooltip,
                        "color": {
                            "condition": {
                                "test": f"datum.Percent >= {target}",
                                "value": "#08796E",
                            },
                            "value": "#C27025",
                        },
                    },
                },
                {
                    "mark": {
                        "type": "rule",
                        "color": "#3754A5",
                        "strokeWidth": 1.7,
                        "strokeDash": [6, 4],
                    },
                    "encoding": {"y": {"datum": target}},
                },
            ],
            "config": {
                "view": {"stroke": None},
                "axis": {"labelColor": "#52647d", "gridColor": "#e6edf4"},
            },
        },
        width="stretch",
        height=232,
        theme=None,
        alt=f"{scale} attendance rates compared with the {target}% target",
    )
    unit = {
        "Daily": "Days",
        "Weekly": "Weeks starting Monday",
        "Monthly": "Months starting on the first",
    }[scale]
    st.caption(
        f"{unit} with saved records · Dashed line at {target}% · Orange bars are below target."
    )


def calendar_html(entries, month):
    days = group_by(entries, lambda e: e.day)
    cells = [
        f'<b class="weekday">{d}</b>'
        for d in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    ]
    for day in Calendar().itermonthdates(month.year, month.month):
        if day.month != month.month:
            cells.append("<span></span>")
            continue
        marks = Counter(e.status for e in days[day])
        klass = "mixed" if len(marks) > 1 else next(iter(marks), "empty").lower()
        detail = " ".join(
            f"{kind[0]}{n if n > 1 else ''}" for kind, n in sorted(marks.items())
        )
        desc = (
            ", ".join(f"{n} {kind.lower()}" for kind, n in marks.items())
            or "No classes"
        )
        cells.append(
            f'<div class="{klass}" aria-label="{day.isoformat()}, {desc}" title="{desc}">{day.day}<small>{detail}</small></div>'
        )
    return '<div class="report-calendar">' + "".join(cells) + "</div>"


def _calendar(entries):
    months = sorted({e.day.replace(day=1) for e in entries}, reverse=True)
    with st.container(key="report-calendar", border=True):
        st.subheader("Attendance calendar")
        month = st.selectbox("Month", months, format_func=lambda d: d.strftime("%B %Y"))
        st.html(calendar_html(entries, month))
        st.caption(
            ("P present · L late · A absent" if report_options.EXTENDED else "P present · A absent")
            + " · Numbers show multiple classes. Blank dates have no records in this view."
        )


def _downloads(views, owner, dates, target, scope):
    view = st.selectbox("Report", list(views))
    rows = views[view]
    if not rows:
        st.info("There are no records in this report.")
        return
    period = " – ".join(d.strftime("%d %b %Y") for d in dates)
    title = f"Attendance · {view}"
    name = f"nexa-{view.lower().replace(' ', '-')}-{dates[0]}-{dates[1]}"
    table = rows
    if any(row.get("Needed") == "Unreachable" for row in rows):
        table = [dict(row, Needed=str(row["Needed"])) for row in rows]
    st.dataframe(table, width="stretch", hide_index=True)
    st.caption(
        "PDF and CSV contain this table. Excel includes all report tables for the current filters."
    )
    tables = [(label, list(items[0]), items) for label, items in views.items() if items]
    metadata = {
        "Account": owner,
        "Period": period,
        "Scope": scope,
        "Target": f"{target}%",
    }
    tables.append(("Filters", list(metadata), [metadata]))
    files = [
        (
            "PDF",
            "pdf",
            "application/pdf",
            partial(pdf_bytes, rows, title, owner, period, target, scope),
        ),
        ("Excel", "xlsx", XLSX, partial(workbook, tables)),
        ("CSV", "csv", "text/csv", partial(csv_bytes, rows)),
    ]
    for col, (label, ext, mime, generate) in zip(st.columns(3), files):
        col.download_button(
            label,
            generate,
            file_name=f"{name}.{ext}",
            mime=mime,
            on_click="ignore",
            icon=":material/download:",
            width="stretch",
            key=f"export-{ext}",
        )


@st.fragment
def dashboard(entries, *, teacher, owner):
    st.header("Attendance reports")
    st.caption("Saved classes only · Times in India" + (" · Late counts as attended" if report_options.EXTENDED else ""))
    if st.button("Refresh reports", icon=":material/refresh:"):
        st.rerun(scope="app")
    if not entries:
        empty_state(
            "No saved attendance yet",
            "Reports appear after the teacher reviews and saves a class.",
        )
        return
    course, period, goal = st.columns([2.2, 2.5, 1])
    subjects = {None: "All subjects", **_subjects(entries)}
    sid = course.selectbox(
        "Subject", list(subjects), format_func=subjects.get, key="report-subject"
    )
    first, last = entries[-1].day, entries[0].day
    dates = period.date_input(
        "Date range",
        (first, last),
        min_value=first,
        max_value=last,
        format="DD/MM/YYYY",
    )
    with goal:
        target = _target("report-target")
    if len(dates) != 2:
        st.info("Select both dates to view this period.")
        return
    selected = [
        e
        for e in entries
        if (sid is None or e.subject_id == sid) and dates[0] <= e.day <= dates[1]
    ]
    if not selected:
        st.info("No classes match these filters. Choose another subject or date range.")
        return
    scope = subjects[sid]
    if teacher:
        people = {
            e.student_id: e.student_label
            + (f" · {e.enrollment}" if e.enrollment else "")
            for e in selected
        }
        people = {
            None: "All students",
            **dict(sorted(people.items(), key=lambda p: p[1])),
        }
        individual = st.selectbox(
            "Student",
            list(people),
            format_func=people.get,
            help="Type a name or student ID to search.",
        )
        if individual is not None:
            scope += f" · {people[individual]}"
            selected = [e for e in selected if e.student_id == individual]
    stats = totals(selected)
    by_subject = summaries(selected, target, teacher)
    shortage = [r for r in by_subject if r["Needed"] != 0]
    metrics(
        [
            ("Attendance", stats["Rate"]),
            ("Classes", stats["Classes"]),
            ("Attended", stats["Attended"]),
            ("Absent", stats["Absent"]),
        ]
    )
    late = f"{stats['Late']} late · " if report_options.EXTENDED else ""
    st.caption(f"{late}{stats['Attended']} of {len(selected)} attendance decisions count toward the rate.")
    if shortage:
        if teacher:
            number = len({r["Student"] for r in shortage})
            st.warning(
                f"{number} {'student is' if number == 1 else 'students are'} below {target}% in at least one subject. See the shortage list below."
            )
        else:
            st.warning(
                f"Below {target}% in {len(shortage)} {'subject' if len(shortage) == 1 else 'subjects'}. See the summary for classes needed in a row."
            )
    else:
        st.success(f"Every subject in this view meets the {target}% target.")
    with st.container(key="report-trend", border=True):
        st.subheader("Attendance trend")
        scale = st.radio(
            "Group by",
            ["Daily", "Weekly", "Monthly"],
            horizontal=True,
            label_visibility="collapsed",
        )
        trend = periods(selected, scale)
        _trend(trend, scale, target)
    if not teacher:
        _calendar(selected)
    elif individual is None:
        if len({e.subject_id for e in selected}) == 1:
            with st.container(key="class-outlook", border=True):
                render_outlook(class_rates(selected))
        else:
            st.caption("Choose a single subject and All students for its class attendance outlook.")
    st.subheader("Details and downloads")
    st.caption(
        "Needed is the number of consecutive classes to reach the target within this selection. Rates are shown to one decimal place, rounded down."
    )
    views = {
        "Summary": by_subject,
        "Shortage list": shortage,
        "Class history": history(selected, teacher),
        f"{scale} totals": trend,
    }
    if teacher:
        views["Subject totals"] = subject_totals(selected)
    if not report_options.EXTENDED:
        for rows in views.values():
            for row in rows:
                row.pop("Late", None)
                row.pop("Enrollment", None)
    _downloads(views, owner, dates, target, scope)


def render_outlook(rates):
    """Keep aggregate estimates separate from individual decisions."""
    st.subheader("Class attendance outlook")
    result = outlook(rates)
    if result is None:
        st.caption(
            f"{len(rates)} of {MIN_CLASSES} group classes available. Each class needs "
            "saved decisions for at least two students to count toward an estimate."
        )
        return
    st.caption(
        f"Based on the last {len(rates)} group classes in this selection. "
        "Each class has equal weight. Late arrivals count as attended."
    )
    metrics([
        ("Next class estimate", f"{result.estimate:.1%}"),
        ("Last class", f"{rates[-1]:.1%}"),
        ("Recent change", f"{result.change * 100:+.1f} pp"),
        ("Average error", f"{result.error * 100:.1f} pp"),
    ])
    points = [
        {"Class": i + 1, "Attendance": value, "Type": "Saved"}
        for i, value in enumerate(rates)
    ]
    points.append({"Class": len(rates) + 1, "Attendance": result.estimate, "Type": "Estimate"})
    st.vega_lite_chart(
        pd.DataFrame(points),
        {
            "mark": {"type": "bar", "cornerRadiusTopLeft": 3, "cornerRadiusTopRight": 3},
            "encoding": {
                "x": {"field": "Class", "type": "ordinal", "sort": None,
                      "axis": {"title": "Classes in chronological order", "labelAngle": 0,
                               "labelOverlap": True}},
                "y": {"field": "Attendance", "type": "quantitative",
                      "scale": {"domain": [0, 1]},
                      "axis": {"format": ".0%", "title": None, "tickCount": 5}},
                "color": {"field": "Type", "type": "nominal",
                          "scale": {"domain": ["Saved", "Estimate"], "range": ["#00786e", "#ba651b"]},
                          "legend": {"orient": "top", "title": None}},
                "tooltip": [{"field": "Type", "type": "nominal"},
                            {"field": "Class", "type": "ordinal"},
                            {"field": "Attendance", "type": "quantitative", "format": ".1%"}],
            },
        },
        height=190, width="stretch", theme=None,
        alt=f"Class attendance by meeting. Final bar is an estimate of {result.estimate:.1%}.",
    )
    st.caption(
        f"{result.method} · Recent change compares the last three classes with the "
        "previous three. Average error measures the last four one-step estimates "
        "in percentage points (pp). Use this estimate for planning only."
    )
    with st.expander("How the outlook works"):
        st.write(
            "For each of the last four classes, both methods use only earlier classes. "
            "Ridge regression learns from three-class sequences. The app uses it only "
            "if its average absolute error beats the three-class average by more than "
            "one percentage point. The same four checks guide this choice, so future "
            "error may be higher. Roster changes and holidays can affect the result."
        )
