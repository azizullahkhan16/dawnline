"""Which days train a model, which choose between models, and which give the final score."""

from dataclasses import dataclass

import pandas as pd

from dawnline.features.build import NEWEST_DEMAND_LAG_HOURS

# The newest full year, so every season is scored once. Nothing about a model is chosen on it:
# a choice made on these days would make their score too good.
HELD_OUT_FIRST_DAY = pd.Timestamp("2026-01-01")

# Each quarter of 2025 is forecast by a model trained only on the days before it, so models are
# compared in every season and never on days they were trained on.
VALIDATION_FIRST_DAYS = (
    pd.Timestamp("2025-01-01"),
    pd.Timestamp("2025-04-01"),
    pd.Timestamp("2025-07-01"),
    pd.Timestamp("2025-10-01"),
)

# A day is forecast the morning before, when the newest known demand is from the day before
# that. So the last day before a scored period could not have been trained on in time.
UNKNOWN_DAYS_BEFORE_A_FORECAST = NEWEST_DEMAND_LAG_HOURS // 24 - 1


@dataclass(frozen=True)
class Fold:
    """Rows to train on and the later rows to score; `name` labels the scored period."""

    name: str
    train: pd.DataFrame
    score: pd.DataFrame


def fold_scoring(features: pd.DataFrame, name: str, first_day: pd.Timestamp, end_day) -> Fold:
    """Score delivery dates from first_day up to, not including, end_day; train on known days."""
    day = features["delivery_date"]
    last_training_day = first_day - pd.Timedelta(days=1 + UNKNOWN_DAYS_BEFORE_A_FORECAST)
    return Fold(
        name=name,
        train=features[day <= last_training_day],
        score=features[(day >= first_day) & (day < end_day)],
    )


def validation_folds(features: pd.DataFrame) -> list[Fold]:
    """One fold per quarter of 2025, oldest first; none uses a held-out day."""
    edges = [*VALIDATION_FIRST_DAYS, HELD_OUT_FIRST_DAY]
    return [
        fold_scoring(features, f"{first_day.year} Q{first_day.quarter}", first_day, end_day)
        for first_day, end_day in zip(edges, edges[1:], strict=False)
    ]


def held_out_fold(features: pd.DataFrame) -> Fold:
    """The final test: train on the known days before the held-out year, score that year."""
    name = f"{HELD_OUT_FIRST_DAY.year} held out"
    return fold_scoring(features, name, HELD_OUT_FIRST_DAY, pd.Timestamp.max)
