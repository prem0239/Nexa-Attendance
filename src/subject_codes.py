"""Subject code handling shared by the teacher and student portals."""

import re
from urllib.parse import parse_qs, urlencode, urlsplit

APP_HOST = "nexaattend-main.streamlit.app"


class SubjectCodeError(ValueError):
    """An actionable validation message that can be shown to the user."""


def clean_code(value):
    code = value.strip()
    if not code:
        raise SubjectCodeError("Enter the subject code your teacher shared.")
    if "://" in code or any(ch in code for ch in ("\r", "\n", "\x00")):
        raise SubjectCodeError("Enter one subject code on a single line.")
    return code


def code_from_input(value):
    """Accept a code or a pasted invitation. Never fetch user-provided URLs."""
    value = value.strip()
    if "://" not in value:
        return clean_code(value)
    try:
        url = urlsplit(value)
        codes = parse_qs(url.query, keep_blank_values=True).get("join_code", [])
    except ValueError as exc:
        raise SubjectCodeError(
            "Paste the full invitation link or enter its subject code."
        ) from exc
    if url.scheme != "https" or url.netloc.lower() != APP_HOST or len(codes) != 1:
        raise SubjectCodeError(
            "Paste a NexaAttend invitation link or enter the subject code."
        )
    return clean_code(codes[0])


def invite_url(code):
    return f"https://{APP_HOST}/?" + urlencode({"join_code": code.strip()})


def code_pattern(code):
    # PostgREST imatch is a case-insensitive PostgreSQL regex. Match the whole
    # literal code, allowing only surrounding whitespace on older records.
    return r"^[[:space:]]*" + re.escape(clean_code(code)) + r"[[:space:]]*$"
