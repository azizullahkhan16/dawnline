import mlflow
import pandas as pd
import pytest

from dawnline.training import train, tune
from dawnline.training.split import validation_folds


@pytest.fixture(scope="module")
def recorded(repo_root) -> pd.DataFrame:
    """The MLflow runs left by a search of two trials."""
    tune.main(["--trials", "2", "--run-name", "search"])
    return mlflow.search_runs(experiment_names=["demand-TEST"]).set_index("tags.mlflow.runName")


def test_the_first_trial_is_the_settings_in_use_scored_as_the_train_command_scores_them(
    recorded, features, region
):
    inputs = train.model_inputs(region)
    scores = pd.concat(train.score_fold(fold, inputs)[1] for fold in validation_folds(features))
    train_commands_score = scores.loc[scores["forecast"] == train.MODEL, "mape_pct"].mean()

    first = recorded.loc["trial 0"]
    assert first["metrics.validation_mape_pct"] == pytest.approx(train_commands_score)
    for name, value in tune.current_settings().items():
        assert first[f"params.{name}"] == str(value)


def test_each_trial_is_recorded_under_the_search_with_its_settings(recorded):
    search = recorded.loc["search"]

    for name in ("trial 0", "trial 1"):
        trial = recorded.loc[name]
        assert trial["tags.mlflow.parentRunId"] == search["run_id"]
        assert 0.03 <= float(trial["params.learning_rate"]) <= 0.2
        assert trial["metrics.validation_mape_pct"] > 0


def test_the_search_reports_its_best_trial_which_is_never_worse_than_where_it_started(recorded):
    search = recorded.loc["search"]
    trials = recorded.loc[["trial 0", "trial 1"], "metrics.validation_mape_pct"]

    assert search["metrics.validation_mape_pct"] == trials.min()
    assert search["metrics.validation_mape_pct_before"] == trials["trial 0"]
    best = trials.idxmin()
    assert search["params.best_num_leaves"] == recorded.loc[best, "params.num_leaves"]
