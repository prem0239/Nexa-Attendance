"""Small, offline nearest-neighbour classifier for attendance questions.

Fit TF-IDF only to the fixed example phrases. No user prompts, names or
attendance records enter the index. The caller controls permissions and
validates numbers separately. A weak or ambiguous match must abstain.
"""

import re
from collections import Counter
from math import hypot, log

_EXAMPLES = {
    "overview": (
        "attendance", "my percentage", "attendance rate", "class records",
        "give me a briefing", "what needs my attention", "where should I start",
        "check my attendance", "attendance stats", "my attendance summary",
        "show my attendance report", "give me an overview", "how am I doing",
        "how many classes have I missed", "absence count", "attendance history",
        "what's my attendance", "show me my class totals", "how is my attendance",
        "summarize my class records", "summarize attendance", "show me the rate now", "show my attendance percentage",
        "what is my current rate", "how many classes have I attended",
        "how many absences do I have", "how often was I late",
        "show the class summary", "give me a breakdown by subject",
        "how many lectures did I miss", "how many days was I present",
        "show me my stats", "where do I stand", "how many classes was I absent",
    ),
    "shortage": (
        "shortage", "how short am I", "below target", "students who need help",
        "who is below the attendance target", "which students have the lowest attendance", "show the shortage list",
        "list everyone under the minimum", "how many classes am I short",
        "which subjects are short of the minimum", "who needs help",
        "which students are falling behind", "who is under the cutoff",
        "am I above the attendance threshold", "who has low attendance",
        "list students below target", "am I meeting the requirement",
        "do I have a shortage", "which courses are below my goal",
    ),
    "plan": (
        "skip class", "can I bunk", "catch up", "am I on track",
        "how can I catch up", "help me recover my attendance",
        "improve my attendance", "keep my attendance up", "maintain my target",
        "raise my percentage", "how do I get to my target",
        "how many classes can I miss", "how many more lectures should I attend",
        "how many classes do I need to attend", "can I reach my goal",
        "how many lectures can I skip", "how many more classes to reach my target",
        "make me a recovery plan", "can I miss the next class",
        "what do I need to do to get back on track", "can I afford to miss a lecture",
        "how to improve my percentage", "how do I raise my attendance",
        "help me meet the minimum", "can I take a day off",
    ),
    "trend": (
        "weekly", "trend", "getting better", "change over time",
        "show weekly trends", "is my attendance improving", "see my progress",
        "are my rates improving", "compare attendance across weeks",
        "has my attendance been getting worse", "are things getting better",
        "compare the weeks", "how has my attendance changed over time",
        "show me the weekly breakdown", "is my rate going up or down",
        "what is the trend by week", "has attendance dropped",
        "is attendance rising or falling", "show progress over time",
    ),
    "review": (
        "review", "unusual patterns", "double check", "any anomalies",
        "review attendance patterns", "what should I double check",
        "find unusual activity", "flag records for review", "look for anomalies",
        "show repeated absences", "which records need a closer look",
        "check for consecutive absences", "what looks unusual",
        "spot irregularities in the records", "find patterns worth checking",
    ),
    "reminders": (
        "draft", "reminders", "compose a friendly note", "write a note",
        "draft attendance reminders", "write a reminder for students below target",
        "help me compose a message", "prepare reminder notes",
        "draft a follow up", "suggest a reminder", "prepare a friendly message",
        "what should I write to students who need help", "reminder drafts",
        "draft a note for the class", "compose a follow up for those falling behind",
    ),
}
_STOP = frozenset(
    "a an and are as at be been by can did do does for from give has have "
    "help how i in is it me my of on or please show should the to was what "
    "when where which who with you your s am tell about kindly want".split()
)


def _words(text):
    return re.findall("[a-z]+", text.lower())


def _features(text):
    terms = [word for word in _words(text) if word not in _STOP]
    return set(terms) | set(zip(terms, terms[1:]))


VOCABULARY = _STOP | frozenset(
    word for phrases in _EXAMPLES.values() for phrase in phrases for word in _words(phrase)
)
_SAMPLES = [
    (intent, _features(phrase))
    for intent, phrases in _EXAMPLES.items() for phrase in phrases
]
_DF = Counter(feature for _, features in _SAMPLES for feature in features)


def _vector(features):
    weights = {
        f: 1 + log((1 + len(_SAMPLES)) / (1 + _DF[f]))
        for f in features
    }
    norm = hypot(*weights.values())
    return {f: weight / norm for f, weight in weights.items()}


_INDEX = [(intent, _vector(features)) for intent, features in _SAMPLES]


def infer_intent(question: str) -> str | None:
    """Vote by cosine similarity over the three closest labeled examples."""
    if not question or len(question) > 240:
        return None
    query = _vector(_features(question))
    if not query or set(query) <= {
        "time", "miss", "students", "student", "class", "classes",
        "lecture", "lectures", "more", "over",
    }:
        return None
    neighbors = sorted(
        (
            (sum(weight * query.get(f, 0) for f, weight in example.items()), label)
            for label, example in _INDEX
        ),
        reverse=True,
    )[:3]
    scores = Counter()
    for similarity, label in neighbors:
        if similarity >= 0.32:
            scores[label] += similarity ** 2
    if not scores:
        return None
    ranked = scores.most_common()
    if len(ranked) > 1 and ranked[0][1] < 1.4 * ranked[1][1]:
        return None
    return ranked[0][0]
