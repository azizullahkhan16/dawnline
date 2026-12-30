import mlflow
import pandas as pd
import pytest

from dawnline.features.build import WEATHER_INPUT_VARIABLES
from dawnline.training import train
from dawnline.training.split import validation_folds


def run_named(name: str) -> pd.Series:
    runs = mlflow.search_runs(experiment_names=["demand-TEST"])
    return runs[runs["tags.mlflow.runName"] == name].iloc[0]


def test_the_model_reads_the_weather_that_last_weeks_demand_cannot_know(features, region):
    inputs = train.model_inputs(region)

    for fold in validation_folds(features):
        _, scores = train.score_fold(fold, inputs)
        mape = scores.set_index("forecast")["mape_pct"]
        assert mape[train.MODEL] < mape["same hour last week"] / 3


def test_training_twice_on_the_same_rows_gives_the_same_forecasts(features, region):
    inputs = train.model_inputs(region)
    fold = validation_folds(features)[0]

    first = train.fit(fold.train, inputs).predict(fold.score[inputs])
    second = train.fit(fold.train, inputs).predict(fold.score[inputs])

    assert (first == second).all()


def test_a_dropped_group_is_not_given_to_the_model(features, region):
    without_weather = train.model_inputs(region, dropped_groups=["weather"])
    fold = validation_folds(features)[0]

    model = train.fit(fold.train, without_weather)

    every_input = train.model_inputs(region)
    assert len(without_weather) == len(every_input) - len(WEATHER_INPUT_VARIABLES)
    assert not [name for name in model.feature_name() if name.startswith("AAA_")]


def test_inputs_whose_name_matches_a_pattern_are_left_out(region):
    patterns = ["*_dew_point_2m", "demand_lag_48h"]

    kept = train.model_inputs(region, dropped_patterns=patterns)

    every_input = train.model_inputs(region)
    assert set(every_input) - set(kept) == {"AAA_dew_point_2m", "demand_lag_48h"}
    assert kept == [column for column in every_input if column in kept]


def test_each_weather_source_fills_the_weather_inputs_from_its_own_columns(
    repo_root, hourly, region
):
    for source, suffix in train.WEATHER_SOURCE_SUFFIXES.items():
        loaded = train.load_features(region, source)

        assert (
            loaded["AAA_temperature_2m"].tolist() == hourly[f"AAA_temperature_2m{suffix}"].tolist()
        )


def test_a_run_records_its_validation_score_and_model_but_not_the_held_out_score(repo_root):
    train.main(["--run-name", "plain"])

    run = run_named("plain")
    assert 0 < run["metrics.validation_mape_pct"] < 5
    assert run["params.num_boost_round"] == str(train.NUM_BOOST_ROUND)
    assert run["params.feature_groups"] == "calendar,demand,weather"
    assert run["params.weather_source"] == "forecast_2_days_ahead"
    assert pd.isna(run.get("metrics.held_out_mape_pct"))
    report = mlflow.artifacts.load_text(f"runs:/{run['run_id']}/scores.txt")
    assert "2025 Q4" in report
    assert "held out" not in report
    saved = mlflow.search_logged_models(
        filter_string=f"source_run_id = '{run['run_id']}'", output_format="list"
    )
    assert [model.name for model in saved] == [train.MODEL]


def test_the_held_out_year_is_scored_only_when_asked_for(repo_root):
    train.main(["--run-name", "final", "--held-out"])

    run = run_named("final")
    assert 0 < run["metrics.held_out_mape_pct"] < 5
    assert "held out" in mlflow.artifacts.load_text(f"runs:/{run['run_id']}/scores.txt")


def test_the_switches_change_the_model_and_are_noted_on_the_run(repo_root, region):
    train.main(
        [
            *("--run-name", "switched"),
            *("--drop-group", "weather"),
            *("--drop-input", "demand_lag_48h"),
            *("--weather-source", "actual"),
        ]
    )

    run = run_named("switched")
    assert run["params.feature_groups"] == "calendar,demand"
    assert run["params.weather_source"] == "actual"
    assert run["params.dropped_inputs"] == "demand_lag_48h"
    kept = train.model_inputs(region, ["weather"], ["demand_lag_48h"])
    assert run["params.inputs"] == str(len(kept))
    # Without the temperature the model is back to guessing from past demand.
    assert run["metrics.validation_mape_pct"] > 5


def test_a_pattern_that_matches_no_input_is_refused_before_anything_is_recorded(repo_root):
    with pytest.raises(SystemExit):
        train.main(["--run-name", "mistyped", "--drop-input", "*_windspeed"])

    recorded = mlflow.search_runs(experiment_names=["demand-TEST"])["tags.mlflow.runName"]
    assert "mistyped" not in recorded.tolist()


def test_dropping_every_group_is_refused(repo_root):
    every_group = ["--drop-group", "calendar", "--drop-group", "demand", "--drop-group", "weather"]

    with pytest.raises(SystemExit):
        train.main(every_group)
