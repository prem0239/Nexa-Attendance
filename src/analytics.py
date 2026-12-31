"""Reporting over saved attendance, with one denominator per recorded decision."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class Plan:
    needed: int | None
    allowed: int
    meets: bool


def plan(attended, total, target):
    """Solve (attended + x)/(total + x) >= target/100 using integer arithmetic."""
    if not 0 <= attended <= total or not 1 <= target <= 100:
        raise ValueError("Invalid attendance totals or target")
    gap = target * total - 100 * attended
    if not total:
        return Plan(1, 0, False)
    if gap <= 0:
        return Plan(0, -gap // target, True)
    needed = None if target == 100 else (gap + 99 - target) // (100 - target)
    return Plan(needed, 0, False)


def percentage(attended, total):
    if not total:
        return "—"
    # Don't display a rounded-up 75% when the student has not reached it.
    tenths = (1000 * attended) // total
    return f"{tenths / 10:g}%"


@dataclass(frozen=True)
class Entry:
    when: datetime
    subject_id: int
    subject: str
    session: str
    student_id: int
    student: str
    enrollment: str
    status: str

    @property
    def day(self):
        return self.when.date()

    @property
    def attended(self):
        return self.status != "Absent"

    @property
    def student_label(self):
        return f"{self.student} (#{self.student_id})"


def saved_entries(rows, *, teacher_id=None, student=None):
    """Fail closed if a query ever returns another account's records."""
    if (teacher_id is None) == (student is None):
        raise ValueError("One signed-in role required")
    entries = []
    seen = set()
    for row in rows:
        course = row["subjects"]
        if student is None:
            if course["teacher_id"] != teacher_id:
                raise ValueError("Teacher mismatch")
            person = row.get("students") or {}
        else:
            if student["student_id"] != row["student_id"]:
                raise ValueError("Student mismatch")
            person = student
        if row["is_present"] is None or not row.get("timestamp"):
            # Legacy records with no decision or date cannot be assigned to a period.
            continue
        when = datetime.fromisoformat(row["timestamp"])
        if when.tzinfo is None:
            raise ValueError("Missing timestamp offset")
        when = when.astimezone(IST)
        session = row.get("session_id") or when.isoformat()
        key = (row["subject_id"], session, row["student_id"])
        if key in seen:
            raise ValueError("Duplicate saved decision")
        seen.add(key)
        code = course["subject_code"]
        subject = f"{course['name'] or 'Untitled'} · {code}"
        status = "Present" if row["is_present"] else "Absent"
        entries.append(
            Entry(
                when,
                row["subject_id"],
                subject,
                session,
                row["student_id"],
                person.get("name") or "Unnamed",
                person.get("enrollment_number") or "",
                "Late" if row.get("is_late") else status,
            )
        )
    return sorted(entries, key=lambda x: x.when, reverse=True)


def counts(entries):
    attended = sum(x.attended for x in entries)
    return {
        "Classes": len(entries),
        "Attended": attended,
        "Late": sum(x.status == "Late" for x in entries),
        "Absent": len(entries) - attended,
        "Rate": percentage(attended, len(entries)),
    }


def group_by(entries, key):
    groups = defaultdict(list)
    for entry in entries:
        groups[key(entry)].append(entry)
    return groups


def bucket(day: date, scale: str):
    if scale == "Weekly":
        return day - timedelta(days=day.weekday())
    if scale == "Monthly":
        return day.replace(day=1)
    return day


def totals(entries):
    """Distinguish class meetings from individual attendance decisions."""
    values = counts(entries)
    return {
        "Classes": len({(e.subject_id, e.session) for e in entries}),
        "Records": values.pop("Classes"),
        **values,
    }


def periods(entries, scale):
    groups = group_by(entries, lambda e: bucket(e.day, scale))
    return [
        {"Period": day.isoformat(), **totals(groups[day])} for day in sorted(groups)
    ]


def subject_totals(entries):
    groups = group_by(entries, lambda e: e.subject_id)
    return sorted(
        [
            {
                "Subject": group[0].subject,
                "Students": len({e.student_id for e in group}),
                **totals(group),
            }
            for group in groups.values()
        ],
        key=lambda row: row["Subject"],
    )


def _person(row, teacher):
    if teacher:
        return {"Student": row.student_label, "Enrollment": row.enrollment}
    return {}


def summaries(entries, target, teacher):
    groups = group_by(entries, lambda e: (e.subject_id, e.student_id))
    rows = []
    for group in groups.values():
        example = group[0]
        stats = counts(group)
        need = plan(stats["Attended"], len(group), target).needed
        rows.append(
            {
                "Subject": example.subject,
                **_person(example, teacher),
                **stats,
                "Target": f"{target}%",
                "Needed": need if need is not None else "Unreachable",
            }
        )
    return sorted(
        rows,
        key=lambda r: (
            r["Attended"] / r["Classes"],
            r["Subject"],
            r.get("Student", ""),
        ),
    )


def history(entries, teacher):
    return [
        {
            "Date (IST)": e.day.isoformat(),
            "Time": e.when.strftime("%H:%M:%S"),
            "Subject": e.subject,
            **_person(e, teacher),
            "Status": e.status,
        }
        for e in entries
    ]
