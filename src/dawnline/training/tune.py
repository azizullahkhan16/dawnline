"""Search for better LightGBM settings on the validation quarters; record each trial in MLflow."""

import argparse
import logging

import mlflow
import optuna
import pandas as pd

from dawnline.config import current_region
from dawnline.features.build import DEFAULT_WEATHER_SOURCE
from dawnline.training.split import validation_folds
from dawnline.training.train import (
    MODEL,
    NUM_BOOST_ROUND,
    PARAMS,
    experiment_name,
    load_features,
    model_inputs,
    score_fold,
)

logger = logging.getLogger(__name__)

# Fixed so that the same data and the same number of trials try the same settings.
SEARCH_SEED = 0
DEFAULT_TRIALS = 50
ROUNDS = "num_boost_round"
TUNED_PARAMS = (
    "learning_rate",
    "num_leaves",
    "min_data_in_leaf",
    "feature_fraction",
    "bagging_fraction",
    "lambda_l2",
)


def suggest_settings(trial: optuna.Trial) -> dict:
    """One candidate value for each tuned setting, drawn from its search range."""
    # These are the settings LightGBM's "Parameters Tuning" page names for accuracy and for
    # over-fitting. Each range spans the values that moved the validation error when the
    # setting was changed alone (docs/PLAN.md, Phase 1).
    return {
        "learning_rate": trial.suggest_float("learning_rate", 0.03, 0.2, log=True),
        # More than 600 rounds lowered the error by under 0.05 points while a run took in
        # proportion longer.
        ROUNDS: trial.suggest_int(ROUNDS, 100, 600, step=50),
        "num_leaves": trial.suggest_int("num_leaves", 8, 63, log=True),
        "min_data_in_leaf": trial.suggest_int("min_data_in_leaf", 10, 200, log=True),
        "feature_fraction": trial.suggest_float("feature_fraction", 0.3, 1.0),
        "bagging_fraction": trial.suggest_float("bagging_fraction", 0.5, 1.0),
        "lambda_l2": trial.suggest_float("lambda_l2", 0.0, 100.0),
    }


def current_settings() -> dict:
    """The tuned settings as the train command uses them now."""
    return {name: PARAMS[name] for name in TUNED_PARAMS} | {ROUNDS: NUM_BOOST_ROUND}


def validation_mape(features: pd.DataFrame, inputs: list[str], settings: dict) -> float:
    """The train command's validation score with these settings: mean MAPE (%) of the folds."""
    params = {**PARAMS, **settings}
    num_boost_round = params.pop(ROUNDS)
    scores = pd.concat(
        score_fold(fold, inputs, params, num_boost_round)[1] for fold in validation_folds(features)
    )
    return float(scores.loc[scores["forecast"] == MODEL, "mape_pct"].mean())


def tune(features: pd.DataFrame, inputs: list[str], trials: int) -> optuna.Study:
    """Run the search; each trial is recorded as a child of the active MLflow run."""

    def objective(trial: optuna.Trial) -> float:
        settings = suggest_settings(trial)
        with mlflow.start_run(run_name=f"trial {trial.number}", nested=True):
            mlflow.log_params(settings)
            error = validation_mape(features, inputs, settings)
            mlflow.log_metric("validation_mape_pct", error)
        return error

    study = optuna.create_study(
        direction="minimize", sampler=optuna.samplers.TPESampler(seed=SEARCH_SEED)
    )
    # The first trial is the settings in use, so every other trial is measured against them
    # and the best of the search can never be worse.
    study.enqueue_trial(current_settings())
    study.optimize(objective, n_trials=trials)
    return study


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--trials",
        type=int,
        default=DEFAULT_TRIALS,
        help="how many sets of settings to try, the one in use included "
        f"(default: {DEFAULT_TRIALS})",
    )
    parser.add_argument("--run-name", default="tuning", help="a label for the search in MLflow")
    args = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    region = current_region()
    features = load_features(region, DEFAULT_WEATHER_SOURCE)

    mlflow.set_experiment(experiment_name(region))
    with mlflow.start_run(run_name=args.run_name):
        study = tune(features, model_inputs(region), args.trials)
        before = study.trials[0].value
        mlflow.log_params({f"best_{name}": value for name, value in study.best_params.items()})
        mlflow.log_param("trials", len(study.trials))
        mlflow.log_metric("validation_mape_pct_before", before)
        mlflow.log_metric("validation_mape_pct", study.best_value)

    logger.info(
        "validation MAPE, mean of the folds: %.2f%% with the settings in use, %.2f%% with the "
        "best of %s trials (trial %s):",
        before,
        study.best_value,
        len(study.trials),
        study.best_trial.number,
    )
    for name, value in study.best_params.items():
        logger.info("  %s: %s", name, value)
    logger.info(
        "To use them, set them in PARAMS and NUM_BOOST_ROUND in dawnline/training/train.py."
    )


if __name__ == "__main__":
    main()
