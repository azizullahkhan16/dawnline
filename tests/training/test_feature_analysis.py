import logging

import numpy as np
import pandas as pd
import pytest

from dawnline.features.build import TARGET
from dawnline.training import feature_analysis, train
from dawnline.training.feature_analysis import GROUP, SINGLE_INPUT, InputSet
from dawnline.training.split import Fold, validation_folds


@pytest.fixture(scope="module")
def analysis(features, region) -> tuple[pd.DataFrame, pd.DataFrame]:
    return feature_analysis.analyse(features, region)


def error_growth(growth: pd.DataFrame, kind: str, name: str) -> float:
    return growth[(growth["kind"] == kind) & (growth["shuffled"] == name)]["mean"].item()


class ForecastFromTwoCopies:
    """Stands in for a model that is right only while its two inputs agree in every hour."""

    def feature_name(self) -> list[str]:
        return ["copy_a", "copy_b"]

    def predict(self, inputs: np.ndarray) -> np.ndarray:
        return 1_000 + inputs[:, 0] - inputs[:, 1]


def test_shuffling_what_demand_follows_raises_the_error_and_what_it_ignores_does_not(analysis):
    _, growth = analysis

    # The test demand is made from the hour and the temperature, and from nothing else.
    assert error_growth(growth, GROUP, "weather") > 5
    assert error_growth(growth, SINGLE_INPUT, "hour") > 1
    assert abs(error_growth(growth, SINGLE_INPUT, "is_holiday")) < 0.1


def test_a_sets_columns_are_shuffled_in_one_order_so_each_hour_stays_whole():
    values = np.arange(200.0)
    rows = pd.DataFrame({TARGET: 1_000.0, "copy_a": values, "copy_b": values})
    fold = Fold(name="any", train=rows, score=rows)
    sets = [
        InputSet(GROUP, "both copies", ["copy_a", "copy_b"]),
        InputSet(SINGLE_INPUT, "copy_a", ["copy_a"]),
    ]

    together, alone = feature_analysis.shuffled_error_growth(ForecastFromTwoCopies(), fold, sets)

    assert together == 0
    assert alone > 1


def test_the_same_model_and_hours_give_the_same_shuffle_results(features, region):
    fold = validation_folds(features)[0]
    model = train.fit(fold.train, train.model_inputs(region))
    sets = feature_analysis.input_sets(region)

    first = feature_analysis.shuffled_error_growth(model, fold, sets)
    second = feature_analysis.shuffled_error_growth(model, fold, sets)

    assert first == second


def test_importance_shares_cover_every_input_and_add_up_to_100(analysis, region):
    importance, _ = analysis

    assert list(importance.index) == train.model_inputs(region)
    assert importance.sum().round(6).tolist() == [100, 100]


def test_the_command_prints_each_table(repo_root, caplog):
    with caplog.at_level(logging.INFO):
        feature_analysis.main(["--top", "3"])

    for heading in ("gain_pct", "station", "weather variable", "one_at_a_time_summed"):
        assert heading in caplog.text
