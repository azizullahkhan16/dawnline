import pandas as pd

from dawnline.training.split import (
    HELD_OUT_FIRST_DAY,
    UNKNOWN_DAYS_BEFORE_A_FORECAST,
    held_out_fold,
    validation_folds,
)


def one_row_per_day() -> pd.DataFrame:
    """Only the column the split reads; the real table has 23 to 25 rows for each day."""
    return pd.DataFrame({"delivery_date": pd.date_range("2024-01-01", "2026-03-31", freq="D")})


def test_the_validation_folds_are_the_four_quarters_before_the_held_out_year():
    folds = validation_folds(one_row_per_day())

    assert [fold.name for fold in folds] == ["2025 Q1", "2025 Q2", "2025 Q3", "2025 Q4"]
    scored_days = pd.concat(fold.score["delivery_date"] for fold in folds)
    assert scored_days.tolist() == pd.date_range("2025-01-01", "2025-12-31", freq="D").tolist()


def test_no_fold_trains_on_a_day_unknown_when_its_first_scored_day_is_forecast():
    """A day is forecast the morning before, knowing demand up to the day before that."""
    features = one_row_per_day()

    for fold in [*validation_folds(features), held_out_fold(features)]:
        newest_known_day = fold.score["delivery_date"].min() - pd.Timedelta(days=2)
        assert fold.train["delivery_date"].max() == newest_known_day
    assert UNKNOWN_DAYS_BEFORE_A_FORECAST == 1


def test_each_fold_trains_on_everything_the_fold_before_it_did_and_more():
    folds = validation_folds(one_row_per_day())

    for earlier, later in zip(folds, folds[1:], strict=False):
        assert set(earlier.train["delivery_date"]) < set(later.train["delivery_date"])


def test_no_validation_fold_touches_the_held_out_year():
    for fold in validation_folds(one_row_per_day()):
        assert fold.train["delivery_date"].max() < HELD_OUT_FIRST_DAY
        assert fold.score["delivery_date"].max() < HELD_OUT_FIRST_DAY


def test_the_held_out_fold_scores_every_day_from_its_first_and_trains_on_none_of_them():
    fold = held_out_fold(one_row_per_day())

    assert fold.score["delivery_date"].min() == HELD_OUT_FIRST_DAY
    assert fold.score["delivery_date"].max() == pd.Timestamp("2026-03-31")
    assert fold.train["delivery_date"].min() == pd.Timestamp("2024-01-01")
    assert fold.train["delivery_date"].max() == pd.Timestamp("2025-12-30")
