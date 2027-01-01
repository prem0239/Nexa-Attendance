"""Language and follow-up examples separate from the model's index."""

import unittest
from datetime import datetime, timedelta

from src.analytics import Entry, IST
from src.attendance_agent import run_agent
from src.intent_model import infer_intent


class IntentTest(unittest.TestCase):
    def test_unseen_paraphrases_for_all_tools(self):
        for intent, questions in {
            "overview": ("Can you kindly summarize my attendance?", "How is my percentage?"),
            "plan": ("What can I do to catch up?", "How can I raise my percentage?"),
            "shortage": ("Which student is falling behind?", "Who has a shortage?"),
            "trend": ("Compare the rate over time", "Is my attendance getting better?"),
            "review": ("What attendance looks unusual?", "Find unusual patterns"),
            "reminders": ("Can you compose a note for me?", "Prepare a friendly reminder"),
        }.items():
            for prompt in questions:
                with self.subTest(prompt=prompt):
                    self.assertEqual(infer_intent(prompt), intent)

    def test_abstain_on_unclear_or_unrelated_prompts(self):
        for question in ("", " ", "forecast the weather", "what is the time?",
                         "review reminders", "attendance " * 24):
            self.assertIsNone(infer_intent(question), question)

    def test_next_action_comes_from_observed_records_and_preserves_threshold(self):
        def overview(marks, teacher=True):
            entries = [
                Entry(datetime(2026, 10, 1, tzinfo=IST) + timedelta(days=i), 1,
                      "Science", str(i), 2, "Mira", "", status)
                for i, status in enumerate(marks)
            ]
            answer = run_agent(entries, teacher=teacher, question="Give me a briefing", target=80)
            self.assertFalse(answer.drafts)
            self.assertEqual(answer.title, "Attendance overview")
            if answer.follow_up:
                return run_agent(entries, teacher=teacher, question=answer.follow_up)
            return None

        self.assertIsNone(overview(["Present"]))
        self.assertEqual(overview(["Late"] * 5).title, "Review patterns")
        recovered = overview(["Present"] * 3 + ["Absent"])
        self.assertEqual(recovered.title, "Reminder drafts")
        self.assertIn("80%", recovered.drafts[0])
        student = overview(["Present"] * 3 + ["Absent"], teacher=False)
        self.assertEqual(student.title, "Attendance plan")
        self.assertEqual(student.rows[0]["Target"], "80%")
        self.assertFalse(student.drafts)
        self.assertEqual(overview(["Present"] * 9).title, "Weekly trend")
