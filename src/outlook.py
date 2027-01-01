"""Subject-level outlook over the most recent saved class meetings."""

from dataclasses import dataclass

import numpy as np

from src.analytics import group_by

MIN_CLASSES = 12
MAX_CLASSES = 30
WINDOW = 3
HOLDOUT = 4


@dataclass(frozen=True)
class Outlook:
    estimate: float
    method: str
    error: float
    change: float


def class_rates(entries):
    """One rate per class in time order. Never merge subjects or forecast an individual."""
    if len({e.subject_id for e in entries}) != 1:
        return []
    groups = group_by(entries, lambda e: e.session)
    meetings = sorted(groups.values(), key=lambda g: (min(e.when for e in g), str(g[0].session)))
    return [
        sum(e.attended for e in group) / len(group)
        for group in meetings if len({e.student_id for e in group}) > 1
    ][-MAX_CLASSES:]


def _moving_mean(values):
    return float(np.mean(values[-WINDOW:]))


def _ridge(values):
    # Train only on earlier three-class windows and the observed next outcome.
    windows = np.lib.stride_tricks.sliding_window_view(values, WINDOW + 1)
    x, y = windows[:, :-1], windows[:, -1]
    center = x.mean(axis=0)
    features = x - center
    weights = np.linalg.solve(
        features.T @ features + 0.05 * np.eye(WINDOW),
        features.T @ (y - y.mean()),
    )
    return float(np.clip(y.mean() + (values[-WINDOW:] - center) @ weights, 0, 1))


def outlook(rates):
    """Use the simpler forecast unless ridge beats it by over one percentage point."""
    values = np.asarray(rates[-MAX_CLASSES:], dtype=float)
    if values.ndim != 1 or not np.isfinite(values).all() or ((values < 0) | (values > 1)).any():
        raise ValueError("Expected class rates between zero and one.")
    if len(values) < MIN_CLASSES:
        return None

    def backtest(predict):
        return float(np.mean([
            abs(predict(values[:i]) - values[i]) for i in range(len(values) - HOLDOUT, len(values))
        ]))

    baseline, regularized = backtest(_moving_mean), backtest(_ridge)
    if regularized + 0.01 < baseline:
        estimate, name, error = _ridge(values), "Ridge regression", regularized
    else:
        estimate, name, error = _moving_mean(values), "Three-class average", baseline
    change = _moving_mean(values) - _moving_mean(values[:-WINDOW])
    return Outlook(estimate, name, error, change)
