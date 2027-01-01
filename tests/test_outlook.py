"""Class-level estimates use historical decisions only."""
from datetime import datetime, timedelta
import unittest
from unittest.mock import patch

from src.analytics import Entry, IST
from src.outlook import _ridge, class_rates, outlook


def entry(n, sid, status, subject=14):
    return Entry(datetime(2026, 8, 1, tzinfo=IST) + timedelta(days=n),
                 subject, "Class", str(n), sid, "Student", "", status)


class ClassOutlookTest(unittest.TestCase):
    def test_one_rate_per_group_and_late_is_attended(self):
        data = [entry(4, 5, "Late"), entry(4, 3, "Absent"), entry(1, 1, "Late"),
                entry(1, 3, "Present"), entry(3, 2, "Present")]
        self.assertEqual(class_rates(data), [1, 0.5])
        self.assertEqual(class_rates([data[0]]), [])
        self.assertEqual(class_rates(data + [entry(2, 7, "Present", 3)]), [])
        self.assertEqual(class_rates([]), [])

    def test_minimum_and_constant(self):
        self.assertIsNone(outlook([0.7] * 11))
        for value in (0, 0.75, 1):
            result = outlook([value] * 12)
            self.assertEqual(result.method, "Three-class average")
            self.assertEqual(result.estimate, value)
            self.assertEqual(result.error, 0)
        for bad in (-0.1, 1.2, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                outlook([bad] * 12)

    def test_rolling_holdout_does_not_train_on_the_test_period(self):
        series = [0.3, 0.9] * 8
        with patch("src.outlook._ridge", wraps=_ridge) as fit:
            result = outlook(series)
        self.assertEqual(result.method, "Ridge regression")
        self.assertEqual([list(c.args[0]) for c in fit.call_args_list],
                         [series[:i] for i in range(12, 17)])
        self.assertTrue(0 <= result.estimate <= 1)
        self.assertLess(result.error, 0.2)
        self.assertAlmostEqual(result.change, 0.2)

    def test_only_latest_thirty_classes(self):
        rates = class_rates([entry(n, sid, "Present" if n >= 10 else "Absent")
                             for n in range(40) for sid in (1, 2)])
        self.assertEqual(rates, [1.0] * 30)
        self.assertEqual(outlook([0.0] * 10 + rates), outlook(rates))
