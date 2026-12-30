"""Train the demand model with LightGBM, score it beside the baselines, record the run in MLflow."""

import argparse
import logging
from collections.abc import Collection
from fnmatch import fnmatchcase
from pathlib import Path

import lightgbm as lgb
import mlflow
import pandas as pd

from dawnline.config import Region, current_region
from dawnline.data.hourly import hourly_table_path
from dawnline.features.build import (
    DEFAULT_WEATHER_SOURCE,
    TARGET,
    WEATHER_SOURCE_SUFFIXES,
    build_features,
    feature_groups,
    features_path,
)
from dawnline.training.evaluate import BASELINES, score_forecasts
from dawnline.training.split import Fold, held_out_fold, validation_folds

logger = logging.getLogger(__name__)

MODEL = "model"
MODEL_FORECAST = "model_forecast_mw"

# The six settings from learning_rate to lambda_l2, and NUM_BOOST_ROUND below, are the best
# of 50 trials of `python -m dawnline.training.tune` on 30 December 2026, rounded. On the
# 2025 validation quarters, with the 31 inputs of that day, they scored 4.51% against
# 5.01% for LightGBM's defaults (docs/PLAN.md, Phase 1). The tuning command starts its
# next search from them.
PARAMS = {
    "objective": "regression",
    "learning_rate": 0.07,
    "num_leaves": 25,
    "min_data_in_leaf": 32,
    "feature_fraction": 0.44,
    "bagging_fraction": 0.51,
    # LightGBM ignores bagging_fraction unless this is above zero (its parameter docs).
    "bagging_freq": 1,
    "lambda_l2": 25.0,
    # Together these make two runs on the same data give the same model, whatever the number
    # of threads. LightGBM's parameter docs ask for a force_* setting beside `deterministic`.
    "deterministic": True,
    "force_row_wise": True,
    "seed": 0,
    # LightGBM prints a line per tree otherwise.
    "verbosity": -1,
}
NUM_BOOST_ROUND = 550


def model_inputs(
    region: Region,
    dropped_groups: Collection[str] = (),
    dropped_patterns: Collection[str] = (),
) -> list[str]:
    """The feature columns a model is trained on, in order; patterns use `*` as a wildcard."""
    return [
        column
        for group, columns in feature_groups(region).items()
        if group not in dropped_groups
        for column in columns
        if not any(fnmatchcase(column, pattern) for pattern in dropped_patterns)
    ]


def experiment_name(region: Region) -> str:
    """The MLflow experiment that holds every run for the region."""
    return f"demand-{region.code}"


def read_table(path: Path, built_by: str) -> pd.DataFrame:
    """The Parquet table at path; exits naming the command that builds it if it is missing."""
    if not path.exists():
        raise SystemExit(f"error: {path} not found. Build it first: uv run python -m {built_by}")
    return pd.read_parquet(path)


def load_features(region: Region, weather_source: str) -> pd.DataFrame:
    """The feature table whose weather inputs come from the given source."""
    if weather_source == DEFAULT_WEATHER_SOURCE:
        return read_table(features_path(region), "dawnline.features.build")
    # The other sources could not be known in time for a real forecast. Their features are
    # built here and never saved, so no later step can pick them up by mistake.
    hourly = read_table(hourly_table_path(region), "dawnline.data.hourly")
    return build_features(hourly, region, weather_source)


def fit(
    train_rows: pd.DataFrame,
    inputs: list[str],
    params: dict = PARAMS,
    num_boost_round: int = NUM_BOOST_ROUND,
) -> lgb.Booster:
    """A model trained on the rows that have demand and every input."""
    usable = train_rows.dropna(subset=[TARGET, *inputs])
    return lgb.train(
        params, lgb.Dataset(usable[inputs], label=usable[TARGET]), num_boost_round=num_boost_round
    )


def score_fold(
    fold: Fold,
    inputs: list[str],
    params: dict = PARAMS,
    num_boost_round: int = NUM_BOOST_ROUND,
) -> tuple[lgb.Booster, pd.DataFrame]:
    """Train on the fold's earlier rows; score the model and the baselines on its later rows."""
    model = fit(fold.train, inputs, params, num_boost_round)
    forecasts = fold.score.assign(**{MODEL_FORECAST: model.predict(fold.score[inputs])})
    scores = score_forecasts(forecasts, {MODEL: MODEL_FORECAST, **BASELINES})
    return model, scores.assign(period=fold.name)


def main(arguments: list[str] | None = None) -> None:
    region = current_region()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-name", help="a label for this run in MLflow")
    parser.add_argument(
        "--drop-group",
        action="append",
        choices=list(feature_groups(region)),
        default=[],
        help="leave one group of inputs out, to see what it adds; repeat to leave out more",
    )
    parser.add_argument(
        "--drop-input",
        action="append",
        default=[],
        metavar="PATTERN",
        help="leave out the inputs whose name matches, with * as a wildcard: 'BOS_*' is one "
        "station, '*_dew_point_2m' one weather variable at every station; repeat for more",
    )
    parser.add_argument(
        "--weather-source",
        choices=list(WEATHER_SOURCE_SUFFIXES),
        default=DEFAULT_WEATHER_SOURCE,
        help="where the weather inputs come from; only the default is known in time for a "
        "real forecast, the others are for experiments",
    )
    parser.add_argument(
        "--held-out",
        action="store_true",
        # Off by default so that the held-out score is not seen, and so not chosen on, while
        # models and features are still being compared.
        help="also score the held-out year; do this once, after every choice has been made",
    )
    args = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    every_input = model_inputs(region)
    for pattern in args.drop_input:
        # A mistyped name would otherwise drop nothing and the run would be recorded as if
        # it had.
        if not any(fnmatchcase(column, pattern) for column in every_input):
            parser.error(f"--drop-input {pattern!r} matches none of the model's inputs")
    inputs = model_inputs(region, args.drop_group, args.drop_input)
    if not inputs:
        parser.error("every input was dropped; a model needs at least one")
    features = load_features(region, args.weather_source)

    # Where runs go is MLflow's own setting, MLFLOW_TRACKING_URI. Unset, MLflow 3.19 writes
    # to a SQLite file, mlflow.db, in the folder the command is run from.
    mlflow.set_experiment(experiment_name(region))
    with mlflow.start_run(run_name=args.run_name):
        kept_groups = [group for group in feature_groups(region) if group not in args.drop_group]
        mlflow.log_params(
            {
                **PARAMS,
                "num_boost_round": NUM_BOOST_ROUND,
                "feature_groups": ",".join(kept_groups),
                "dropped_inputs": ",".join(args.drop_input),
                "weather_source": args.weather_source,
                "inputs": len(inputs),
            }
        )
        scores = [score_fold(fold, inputs)[1] for fold in validation_folds(features)]
        model_by_fold = pd.concat(scores).query("forecast == @MODEL")
        for step, mape in enumerate(model_by_fold["mape_pct"], start=1):
            mlflow.log_metric("validation_mape_pct_by_fold", mape, step=step)
        # The one number runs are compared on.
        mlflow.log_metric("validation_mape_pct", model_by_fold["mape_pct"].mean())

        final = held_out_fold(features)
        if args.held_out:
            model, held_out_scores = score_fold(final, inputs)
            scores.append(held_out_scores)
            held_out_model = held_out_scores.query("forecast == @MODEL").iloc[0]
            mlflow.log_metric("held_out_mape_pct", held_out_model["mape_pct"])
            mlflow.log_metric("held_out_bias_pct", held_out_model["bias_pct"])
        else:
            model = fit(final.train, inputs)
        # The model saved is the one trained on every day before the held-out year, whether or
        # not that year was scored: it is the candidate this run would put forward.
        mlflow.lightgbm.log_model(
            model,
            name=MODEL,
            input_example=final.train[inputs].tail(1),
            # Named here because MLflow otherwise works them out by loading the model in a
            # second process, which took 16 to 30 seconds a run on the laptop this was
            # written on. The model is a plain LightGBM file and needs nothing else.
            pip_requirements=[f"lightgbm=={lgb.__version__}"],
        )

        table = pd.concat(scores, ignore_index=True).set_index(["period", "forecast"])
        report = table.reset_index().to_string(index=False, float_format=lambda v: f"{v:.2f}")
        mlflow.log_text(report, "scores.txt")
    logger.info("%s", report)
    logger.info("validation MAPE, mean of the folds: %.2f%%", model_by_fold["mape_pct"].mean())


if __name__ == "__main__":
    main()
