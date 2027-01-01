"""Local, read-only planner for the signed-in user's filtered attendance.

The model may select a tool. It never supplies facts, identities, database
filters or function arguments. Only the caller can supply authorized entries.
"""

import re
from dataclasses import dataclass, field

from src.analytics import counts, group_by, percentage, periods, plan, totals
from src.intent_model import VOCABULARY, infer_intent


@dataclass(frozen=True)
class Answer:
    title: str
    message: str
    steps: tuple[str, ...] = ()
    rows: list[dict] = field(default_factory=list)
    drafts: list[str] = field(default_factory=list)
    follow_up: str | None = None


@dataclass(frozen=True)
class _Request:
    intent: str
    target: int
    attend: int
    miss: int
    scale: str


_ACTIONS = {
    "attendance overview": "overview",
    "who is below target": "shortage",
    "how many classes do i need": "plan",
    "weekly trend": "trend",
    "review patterns": "review",
    "draft reminders": "reminders",
}
_WORDS = set("""
    attendance attend attended attending need needed require reach miss missed skip
    recover raise keep safe goal target percent what happens if i the next one
    class classes session sessions lesson lessons lecture lectures my rate all
    can may how many do will is a an and or by at to for who which are in
    below less than under with show me where am get up help catch getting
    better overview summary report reports shortage shortages plan trend
    daily weekly monthly review patterns draft reminder reminders must still skipped student total
""".split())
_FORECAST = re.compile(
    r"\b(attend|miss|skip)\s+(?:the\s+)?(?:next\s+)?(\d{1,4}|a|one|class|lecture|session)\b"
)
_TARGET = re.compile(r"\b(\d{1,3})\s*(?:%(?!\w)|percent\b)")
_HELP = Answer(
    "Try another question",
    "Use the filters to select a subject or student. Leave names, codes and dates "
    "out of your question. Try “Attendance overview” or “What if I miss 2 classes?”",
)
_NUMBERS = Answer(
    "Check your numbers",
    "Use a single whole target from 1% to 100%. For a scenario, try "
    "“What if I attend 3 classes and miss 1?”",
)
_ONE_TASK = Answer(
    "Choose one action",
    "Ask for a trend, a review of repeated patterns or drafts for students below target "
    "separately. Drafts are only available for students below the target.",
)


def _quantities(text, words, target):
    """Extract one target and a single, unambiguous class-count scenario."""
    goals = list(_TARGET.finditer(text))
    if len(goals) > 1:
        return _NUMBERS
    if goals:
        before = text[:goals[0].start()]
        if re.search(r"\b(?:miss|skip|attend|attended|missed|skipped)\s*$", before):
            # “Can I miss 20%?” is not a request for a 20% attendance goal.
            return _NUMBERS
        target = int(goals[0][1])
        if not 1 <= target <= 100:
            return _NUMBERS
    query = _TARGET.sub(" ", text)
    scenario = {}
    for action, number in _FORECAST.findall(query):
        key = "attend" if action == "attend" else "miss"
        amount = int(number) if number.isdigit() else 1
        if key in scenario or not 1 <= amount <= 1000:
            return _NUMBERS
        scenario[key] = amount
    # Never use unmatched numbers as IDs, dates or assumed class counts.
    remainder = _FORECAST.sub("", query)
    if re.search(r"[0-9%]|\bpercent\b", remainder):
        return _NUMBERS
    if "if" in words and not scenario:
        return _NUMBERS
    if scenario and (
        words & {"or", "days", "day", "weeks", "week", "monthly", "daily", "weekly"}
        or re.search(r"\band\s+(?:attend|miss|skip)\b", remainder)
    ):
        return _NUMBERS
    return target, scenario


def _request(question, teacher, target):
    if not isinstance(question, str) or len(question) > 240:
        return _HELP
    text = " ".join(question.lower().split()).strip(" ?!.").replace("?", " ")
    text = re.sub(r"\b(what|how|who)['’]s\b", r"\1 is", text)
    # Normalize explicit grouping requests before checking the vocabulary.
    for unit, scale in (("day", "daily"), ("week", "weekly"), ("month", "monthly")):
        text = re.sub(rf"\b(?:per|by) {unit}\b", scale, text)
    words = set(re.findall("[a-z]+", text))
    drafting = bool(words & {"draft", "compose", "prepare", "write"}) and bool(
        words & {"reminder", "reminders", "message", "note", "notes", "students"}
    )
    if words.intersection({
        "send", "email", "notify", "text", "post", "delete", "erase",
        "mark", "edit", "update", "remove", "add", "save",
        "export", "share", "upload", "register", "set", "reset", "correct",
    }) or (words & {"write", "message"} and not drafting) or (
        "change" in words and "change over time" not in text
    ):
        return Answer(
            "Read-only assistant",
            "I can analyse saved records and prepare drafts for teachers. "
            "I cannot change attendance or send messages.",
        )
    if not text or not re.fullmatch("[a-z0-9 %]+", text):
        return _HELP
    if words - _WORDS - VOCABULARY:
        return _HELP
    if re.search(r"\b(when|what time|(?:next|current) (?:day|week)|(?:for|in) [a-z]$)\b", text):
        return _HELP
    quantities = _quantities(text, words, target)
    if isinstance(quantities, Answer):
        return quantities
    target, scenario = quantities

    intent = _ACTIONS.get(text)
    if not intent:
        intent = infer_intent(text)
    drafts = drafting or intent == "reminders" or bool(words & {"reminders", "reminder", "draft", "drafts"})
    review = bool(words & {"review", "patterns", "anomalies", "irregularities"})
    trend = bool(words & {"trend", "daily", "weekly", "monthly"})
    history = bool(words & {"missed", "skipped", "attended", "did"})
    if len(words & {"daily", "weekly", "monthly"}) > 1:
        return _ONE_TASK
    if drafts and words & {"everyone", "all", "above"}:
        return _ONE_TASK
    if sum((drafts, review, trend, bool(scenario))) > 1 or (
        (trend or review) and words & {"below", "under", "shortage"}
    ):
        return _ONE_TASK
    if "above" in words and words & {"who", "students", "list", "show", "which"}:
        return _HELP
    if history and scenario:
        # A question about saved attendance must never add future classes.
        if "if" in words:
            return _NUMBERS
        intent, scenario = "overview", {}
    elif scenario:
        intent = "plan"
    elif drafts:
        intent = "reminders"
    elif words & {"below", "shortage", "shortages", "under"}:
        intent = "shortage"
    elif trend:
        intent = "trend"
    elif history and words & {"missed", "skipped", "miss", "skip", "attend", "attended"}:
        intent = "overview"
    elif words & {"miss", "skip", "reach", "recover"} or (
        ("classes" in words or "how many" in text)
        and (_TARGET.search(text) or words & {"need", "needed", "must"})
    ):
        intent = "plan"
    if intent not in _ACTIONS.values():
        return _HELP
    if not teacher and intent in ("reminders", "review"):
        return Answer("Teacher tool", "Only teachers can review patterns or draft reminders.")
    scale = "Daily" if "daily" in words else "Monthly" if "monthly" in words else "Weekly"
    return _Request(intent, target, scenario.get("attend", 0), scenario.get("miss", 0), scale)


def _trend(entries, scale, steps):
    rows = periods(entries, scale)
    unit = "period" if len(rows) == 1 else "periods"
    steps.append(f"Grouped decisions into {len(rows)} recorded {unit}")
    if len(rows) < 2:
        message = "More than one recorded period is needed to compare attendance."
    else:
        previous, latest = rows[-2:]
        message = (
            f"Attendance went from {previous['Rate']} to {latest['Rate']} "
            f"in the last two recorded periods. The latest period may be incomplete."
        )
        steps.append("Compared the two most recent recorded periods")
    return Answer(f"{scale} trend", message, tuple(steps), rows)


def _subject_name(entry):
    # The saved reporting label ends in the subject's private invitation code.
    return entry.subject.rsplit(" · ", 1)[0]


def subject_label(entry):
    """Disambiguate saved subjects without exposing their invitation codes."""
    if " · " not in entry.subject:
        return entry.subject
    return f"{_subject_name(entry)} (#{entry.subject_id})"


def _review(groups, steps):
    findings = []
    for group in groups.values():
        recent = sorted(group, key=lambda e: e.when, reverse=True)[:5]
        last = recent[0]
        if len(recent) >= 3 and all(not e.attended for e in recent[:3]):
            reason = "Absent in all 3 latest classes"
        elif len(recent) == 5 and sum(e.status == "Late" for e in recent) >= 3:
            reason = "Late in at least 3 of the latest 5 classes"
        else:
            continue
        findings.append({
            "Student": last.student_label, "Subject": subject_label(last),
            "Latest date": last.day.isoformat(), "Observation": reason,
        })
    steps.append("Checked recent absences and late arrivals per student and subject")
    message = (
        "Check the saved roll before following up. These patterns do not establish misconduct."
        if findings else "No repeated pattern met either review rule."
    )
    return Answer(
        "Review patterns",
        message + " Rules cover 3 consecutive absences or at least 3 late arrivals in the last 5 classes.",
        tuple(steps), findings,
    )


def _advice(result, target):
    if result.needed is None:
        return "With at least one absence, 100% is unreachable for this selection."
    if result.needed:
        n = result.needed
        return f"Attend the next {n} {'class' if n == 1 else 'classes'} in a row to reach {target}%."
    if not result.allowed:
        return f"At or above {target}%. One more absence would put the rate below target."
    n = result.allowed
    return f"Up to {n} more {'absence' if n == 1 else 'absences'} would keep the rate at or above {target}%."


def _draft(group, attended, classes, rate, advice):
    # Saved subject labels include a join code. Do not copy it into messages.
    entry = group[0]
    subject = _subject_name(entry)
    first = min(e.day for e in group)
    last = max(e.day for e in group)
    period = f"on {first}" if first == last else f"from {first} to {last}"
    return (
        f"Hello {' '.join(entry.student.split())}, your attendance for "
        f"{' '.join(subject.split())} {period} is {attended}/{classes} "
        f"({rate}). {advice} Please let me know if any entry needs review."
    )


def _next_check(groups, teacher, below, at_risk, target, steps):
    """Choose the next useful check from what the overview actually found."""
    if teacher:
        # Check the roll first, including students who currently meet the target.
        eligible = {k: g for k, g in groups.items() if len(g) >= 3}
        if eligible:
            findings = _review(eligible, steps).rows
            if findings:
                n = len(findings)
                note = f"Found {n} repeated attendance {'pattern' if n == 1 else 'patterns'} to verify."
                return note, "Review patterns"
        if below:
            return "", f"Draft reminders for students below {target}%"
    elif below or at_risk:
        return "", f"What if I attend 2 classes at {target}%?"
    if len({e.day.isocalendar()[:2] for g in groups.values() for e in g}) > 1:
        return "", "Weekly trend"
    return "", None


def run_agent(entries, *, teacher: bool, question: str, target: int = 75) -> Answer:
    """Use only entries authorized by analytics.saved_entries and the current UI filters."""
    if type(teacher) is not bool or type(target) is not int or not 1 <= target <= 100:
        raise ValueError("Invalid role or target")
    entries = list(entries)
    if not teacher and len({e.student_id for e in entries}) > 1:
        raise ValueError("Student mismatch")
    task = _request(question, teacher, target)
    if isinstance(task, Answer):
        return task
    if not entries:
        return Answer("No attendance data", "No saved decisions match the selected filters.")

    label = "decision" if len(entries) == 1 else "decisions"
    steps = [f"Read {len(entries)} saved attendance {label}"]
    if task.intent == "trend":
        return _trend(entries, task.scale, steps)
    groups = group_by(entries, lambda e: (e.student_id, e.subject_id))
    if task.intent == "review":
        return _review(groups, steps)

    target = task.target
    forecast = bool(task.attend or task.miss)
    if forecast:
        steps.append(f"Simulated {task.attend} attended and {task.miss} missed per subject")
    steps.append(f"Checked each student and subject against {target}%")
    rows, drafts = [], []
    below = at_risk = 0
    for group in groups.values():
        first = group[0]
        stats = counts(group)
        attended = stats["Attended"] + task.attend
        classes = stats["Classes"] + task.attend + task.miss
        if attended * 100 < target * classes:
            below += 1
        elif task.intent in ("shortage", "reminders"):
            continue

        result = plan(attended, classes, target)
        row = {"Subject": subject_label(first)}
        if teacher:
            row["Student"] = first.student_label
        if forecast:
            row["Now"] = stats["Rate"]
            stats.update(Attended=attended, Classes=classes, Rate=percentage(attended, classes))
            stats["Absent"] += task.miss
        row.update(stats)
        row["Target"] = f"{target}%"
        row["Needed"] = str(result.needed) if result.needed is not None else "Unreachable"
        if task.intent in ("overview", "plan"):
            row["Can miss"] = result.allowed
            if task.intent == "overview":
                row["After 1 absence"] = percentage(attended, classes + 1)
                if result.meets and not result.allowed:
                    at_risk += 1
        row["Advice"] = _advice(result, target)
        rows.append(row)
        if task.intent == "reminders":
            drafts.append(_draft(group, attended, classes, row["Rate"], row["Advice"]))

    if below:
        label = "result" if below == 1 else "results"
        steps.append(f"Calculated recovery for {below} below-target {label}")
    if task.intent == "reminders":
        if drafts:
            steps.append("Prepared individual drafts for teacher review")
        label = "draft" if len(drafts) == 1 else "drafts"
        message = f"{len(drafts)} {label} for attendance below {target}%. Nothing was sent."
        return Answer("Reminder drafts", message, tuple(steps), rows, drafts)

    label = "result" if len(groups) == 1 else "results"
    status = f"{below} of {len(groups)} {label} below {target}%."
    if len(groups) == 1:
        status = f"Attendance is {'below' if below else 'at or above'} {target}%."
    if task.intent == "shortage":
        return Answer("Below target", status, tuple(steps), rows)

    if task.intent == "overview":
        steps.append("Checked whether one more absence would put a passing rate below target")
    else:
        steps.append("Calculated how many classes can be missed while meeting the target")
    if len(rows) == 1:
        row = rows[0]
        message = f"{row['Attended']}/{row['Classes']} attended ({row['Rate']}). {row['Advice']}"
    elif task.intent == "plan":
        message = status + " Each subject is planned separately."
    else:
        overall = totals(entries)
        message = (
            f"{overall['Attended']}/{overall['Records']} attended ({overall['Rate']}). "
            f"Late arrivals count as attended. {status}"
        )
        if at_risk:
            label = "rate" if at_risk == 1 else "rates"
            message += f" One more absence would put {at_risk} currently passing {label} below target."
    if forecast:
        message = f"Scenario per subject with {task.attend} attended and {task.miss} missed. " + message
    if task.intent == "plan":
        return Answer("Attendance plan", message, tuple(steps), rows)
    note, action = _next_check(groups, teacher, below, at_risk, target, steps)
    return Answer("Attendance overview", (message + " " + note).strip(),
                  tuple(steps), rows, follow_up=action)
