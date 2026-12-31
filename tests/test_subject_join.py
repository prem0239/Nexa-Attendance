"""Run the real join dialogs and PostgREST client with local, fictional data."""

import json
import re
import sys
import unittest
from unittest.mock import Mock, patch

import httpx
from postgrest import SyncPostgrestClient
from streamlit.testing.v1 import AppTest

from src.subject_codes import SubjectCodeError, code_from_input, invite_url


class SubjectJoinTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(patch.dict(sys.modules, {"src.database.config": Mock()}))

    def setUp(self):
        from src.database import db

        self.db = db
        self.subjects = [
            {
                "subject_id": 16,
                "subject_code": "  cs101 ",
                "name": "Computing",
                "section": "A",
            },
            {
                "subject_id": 21,
                "subject_code": "C++ & DB#1",
                "name": "Programming",
                "section": "B",
            },
        ]
        self.members = []
        self.offline = False
        http = self.enterContext(
            httpx.Client(transport=httpx.MockTransport(self.handle))
        )
        client = SyncPostgrestClient("https://example.test/", http_client=http)
        self.enterContext(patch.object(db, "supabase", client))

    def handle(self, request):
        params = request.url.params
        if self.offline:
            return httpx.Response(
                503,
                json={
                    "message": "Temporary failure",
                    "code": "503",
                    "details": "",
                    "hint": "",
                },
            )
        if request.url.path == "/subjects":
            if request.method == "POST":
                row = dict(json.loads(request.content), subject_id=30)
                self.subjects.append(row)
                return httpx.Response(201, json=[row])
            self.assertEqual(params["limit"], "2")
            self.assertTrue(params["subject_code"].startswith("imatch."))
            # Translate the PostgreSQL whitespace class for Python's regex engine.
            pattern = (
                params["subject_code"]
                .removeprefix("imatch.")
                .replace("[[:space:]]", r"\s")
            )
            rows = [
                s
                for s in self.subjects
                if re.search(pattern, s["subject_code"], re.IGNORECASE)
            ]
            return httpx.Response(200, json=rows[:2])
        self.assertEqual(request.url.path, "/subject_students")
        if request.method == "POST":
            self.members.append(json.loads(request.content))
            return httpx.Response(201, json=self.members[-1:])
        rows = [
            m for m in self.members if all(params[k] == f"eq.{v}" for k, v in m.items())
        ]
        return httpx.Response(200, json=rows)

    def manual(self, value):
        app = AppTest.from_string(
            "import streamlit as st\n"
            "from src.components.dialog_enroll import enroll_dialog\n"
            "st.session_state.student_data = {'student_id': 9}\n"
            "enroll_dialog()",
            default_timeout=10,
        ).run()
        app.text_input[0].set_value(value)
        app.form_submit_button[0].click().run()
        self.assertFalse(app.exception)
        return app

    def test_old_codes_in_any_case_and_whitespace(self):
        for value in ("CS101", "cs101", "  Cs101\t"):
            self.assertEqual(self.db.find_subject_by_code(value)["subject_id"], 16)
        self.manual("  cS101 ")
        self.assertEqual(self.members, [{"student_id": 9, "subject_id": 16}])

    def test_duplicate_join_is_idempotent(self):
        self.manual("CS101")
        app = self.manual("cs101")
        self.assertIn("already enrolled", app.info[0].value)
        self.assertEqual(len(self.members), 1)

    def test_special_characters_survive_share_and_paste(self):
        code = self.subjects[1]["subject_code"]
        link = invite_url(code)
        self.assertEqual(code_from_input(link), code)
        self.manual(link)
        self.assertEqual(self.members, [{"student_id": 9, "subject_id": 21}])

    def test_qr_requires_confirmation(self):
        app = AppTest.from_string(
            "import streamlit as st\n"
            "from src.components.dialog_auto_enroll import auto_enroll_dialog\n"
            "st.session_state.student_data = {'student_id': 9}\n"
            "if 'join_code' in st.query_params: auto_enroll_dialog(st.query_params['join_code'])",
            default_timeout=10,
        )
        app.query_params["join_code"] = "cS101"
        app.run()
        self.assertFalse(app.exception)
        self.assertFalse(self.members)
        self.assertIn("Computing", app.text[0].value)
        next(b for b in app.button if b.label == "Join subject").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(self.members, [{"student_id": 9, "subject_id": 16}])
        self.assertNotIn("join_code", app.query_params)

    def test_wrong_code_does_not_match_wildcards_or_prefixes(self):
        for invalid in (
            "CS",
            ".*",
            "%",
            "_",
            "*",
            "CS10.",
            "CS 101",
            "CS101X",
            "CS10_",
        ):
            self.assertIsNone(self.db.find_subject_by_code(invalid))
        self.assertIn("No subject matches", self.manual("not-a-code").error[0].value)
        self.assertFalse(self.members)

    def test_invalid_link_or_empty_input(self):
        for invalid in (
            " ",
            "https://example.test/?join_code=CS101",
            invite_url("a") + "&join_code=b",
            invite_url(""),
        ):
            with self.assertRaises(SubjectCodeError):
                code_from_input(invalid)
        self.assertFalse(self.members)

    def test_new_codes_normalize_and_reject_duplicates(self):
        self.db.create_subject(" gIs102 ", " GIS ", " A ", 2)
        self.assertEqual(self.subjects[-1]["subject_code"], "GIS102")
        self.assertEqual(self.db.find_subject_by_code("gis102")["subject_id"], 30)
        for value in (" Cs101 ", "GIS102", "  "):
            with self.assertRaises(SubjectCodeError):
                self.db.create_subject(value, "Another", "B", 2)
        self.assertEqual(len(self.subjects), 3)

    def test_ambiguous_subject_cannot_be_joined(self):
        self.subjects.append(
            dict(self.subjects[0], subject_id=27, subject_code="CS101")
        )
        app = self.manual("cs101")
        self.assertIn("More than one", app.warning[0].value)
        self.assertFalse(self.members)

    def test_database_error_is_not_reported_as_missing_code(self):
        self.offline = True
        app = self.manual("CS101")
        self.assertIn("Couldn’t check", app.error[0].value)
        self.assertFalse(self.members)
