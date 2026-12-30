import mlflow
import numpy as np
import pandas as pd
import pytest

from dawnline.config import REGION_ENV_VAR, REGIONS, Region, WeatherStation
from dawnline.data import weather
from dawnline.data.hourly import hourly_table_path
from dawnline.features.build import build_features, features_path
from dawnline.training import train
from dawnline.training.split import validation_folds

REGION = Region(
    code="TEST",
    name="Test region",
    time_zone="America/New_York",
    plausible_demand_mw=(1_000, 5_000),
    weather_stations=(WeatherStation("AAA", "Place A", 42.5, -71.25),),
)
# Each weather source holds the day's temperature plus its own offset, so a table shows which
# source it was built from.
SOURCE_OFFSETS = {"_previous_day2": 0.0, "_previous_day1": 100.0, "": 200.0}


@pytest.fixture(scope="module")
def hourly() -> pd.DataFrame:
    """Two years and a month of hours where demand follows the hour and the day's temperature."""
    utc_end = pd.date_range("2024-01-01 06:00", "2026-02-01 05:00", freq="h", tz="UTC")
    local_end = utc_end.tz_convert(REGION.time_zone).tz_localize(None)
    # One temperature per day with no pattern from week to week, so last week's demand is a
    # poor guide and only a model that reads the temperature can forecast well.
    days = local_end.normalize()
    daily_temperature = pd.Series(
        np.random.default_rng(seed=0).uniform(-10, 30, size=days.nunique()), index=days.unique()
    )
    temperature = daily_temperature.reindex(days).to_numpy()
    demand = 2_000 + 20 * local_end.hour + 25 * temperature
    table = pd.DataFrame(
        {
            "utc_end": utc_end,
            "local_end": local_end,
            "demand_mw": demand,
            "forecast_mw": demand * 1.02,
        }
    )
    for variable in weather.VARIABLES:
        for suffix, offset in SOURCE_OFFSETS.items():
            table[f"AAA_{variable}{suffix}"] = temperature + offset
    return table


@pytest.fixture(scope="module")
def features(hourly) -> pd.DataFrame:
    return build_features(hourly, REGION)


@pytest.fixture(scope="module")
def repo_root(hourly, features, tmp_path_factory):
    """A folder standing in for the repository's root, with its own MLflow store.

    Shared by the module because creating an MLflow database takes several seconds.
    """
    root = tmp_path_factory.mktemp("repo")
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(root)
        patch.setitem(REGIONS, "TEST", REGION)
        patch.setenv(REGION_ENV_VAR, "TEST")
        patch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{(root / 'mlflow.db').as_posix()}")
        for table, path in ((hourly, hourly_table_path(REGION)), (features, features_path(REGION))):
            path.parent.mkdir(parents=True)
            table.to_parquet(path, index=False)
        yield root


def run_named(name: str) -> pd.Series:
    runs = mlflow.search_runs(experiment_names=["demand-TEST"])
    return runs[runs["tags.mlflow.runName"] == name].iloc[0]


def test_the_model_reads_the_weather_that_last_weeks_demand_cannot_know(features):
    inputs = train.model_inputs(REGION)

    for fold in validation_folds(features):
        _, scores = train.score_fold(fold, inputs)
        mape = scores.set_index("forecast")["mape_pct"]
        assert mape[train.MODEL] < mape["same hour last week"] / 3


def test_training_twice_on_the_same_rows_gives_the_same_forecasts(features):
    inputs = train.model_inputs(REGION)
    fold = validation_folds(features)[0]

    first = train.fit(fold.train, inputs).predict(fold.score[inputs])
    second = train.fit(fold.train, inputs).predict(fold.score[inputs])

    assert (first == second).all()


def test_a_dropped_group_is_not_given_to_the_model(features):
    without_weather = train.model_inputs(REGION, dropped_groups=["weather"])
    fold = validation_folds(features)[0]

    model = train.fit(fold.train, without_weather)

    assert len(without_weather) == len(train.model_inputs(REGION)) - len(weather.VARIABLES)
    assert not [name for name in model.feature_name() if name.startswith("AAA_")]


def test_each_weather_source_fills_the_weather_inputs_from_its_own_columns(repo_root, hourly):
    for source, suffix in train.WEATHER_SOURCE_SUFFIXES.items():
        loaded = train.load_features(REGION, source)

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


def test_the_switches_change_the_model_and_are_noted_on_the_run(repo_root):
    train.main(["--run-name", "switched", "--drop-group", "weather", "--weather-source", "actual"])

    run = run_named("switched")
    assert run["params.feature_groups"] == "calendar,demand"
    assert run["params.weather_source"] == "actual"
    assert run["params.inputs"] == str(len(train.model_inputs(REGION, ["weather"])))
    # Without the temperature the model is back to guessing from past demand.
    assert run["metrics.validation_mape_pct"] > 5


def test_dropping_every_group_is_refused(repo_root):
    every_group = ["--drop-group", "calendar", "--drop-group", "demand", "--drop-group", "weather"]

    with pytest.raises(SystemExit):
        train.main(every_group)
