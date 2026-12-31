"""Show which inputs the demand model relies on: LightGBM's own importance, then shuffled inputs."""

import argparse
import logging
from dataclasses import dataclass

import lightgbm as lgb
import numpy as np
import pandas as pd

from dawnline.config import Region, current_region
from dawnline.features.build import (
    DEFAULT_WEATHER_SOURCE,
    TARGET,
    WEATHER_INPUT_VARIABLES,
    feature_groups,
)
from dawnline.training.evaluate import mape_pct
from dawnline.training.split import Fold, validation_folds
from dawnline.training.train import fit, load_features, model_inputs

logger = logging.getLogger(__name__)

# One shuffle is one draw of chance, so each set is shuffled several times and the results
# averaged. Five is the default of scikit-learn's permutation_importance (n_repeats).
SHUFFLES_PER_FOLD = 5
SHUFFLE_SEED = 0

GROUP = "group"
STATION = "station"
WEATHER_VARIABLE = "weather variable"
SINGLE_INPUT = "single input"


@dataclass(frozen=True)
class InputSet:
    """Inputs that are shuffled together; `kind` says what they have in common."""

    kind: str
    name: str
    columns: list[str]


def input_sets(region: Region) -> list[InputSet]:
    """Every set worth shuffling: each group, station and weather variable, then each input."""
    groups = feature_groups(region)
    stations = [station.code for station in region.weather_stations]
    return [
        *(InputSet(GROUP, name, columns) for name, columns in groups.items()),
        *(
            InputSet(STATION, code, [f"{code}_{variable}" for variable in WEATHER_INPUT_VARIABLES])
            for code in stations
        ),
        *(
            InputSet(WEATHER_VARIABLE, variable, [f"{code}_{variable}" for code in stations])
            for variable in WEATHER_INPUT_VARIABLES
        ),
        *(InputSet(SINGLE_INPUT, column, [column]) for column in model_inputs(region)),
    ]


def lightgbm_importance(models: list[lgb.Booster]) -> pd.DataFrame:
    """Each input's share (%) of the models' splits and of their error reduction ("gain")."""
    shares = {}
    for kind in ("split", "gain"):
        per_model = [
            pd.Series(model.feature_importance(importance_type=kind), index=model.feature_name())
            for model in models
        ]
        # Shares, not raw values: gain grows with the amount of training data, so the fold
        # with the most data would otherwise outweigh the others in the average.
        shares[f"{kind}_pct"] = pd.concat(
            [importance / importance.sum() * 100 for importance in per_model], axis=1
        ).mean(axis=1)
    return pd.DataFrame(shares).rename_axis("input")


def shuffled_error_growth(model: lgb.Booster, fold: Fold, sets: list[InputSet]) -> list[float]:
    """Growth in the fold's MAPE (percentage points) when each set is shuffled across its hours."""
    inputs = model.feature_name()
    rows = fold.score.dropna(subset=[TARGET, *inputs])
    actual = rows[TARGET]
    # A plain array, because the model is asked for a forecast hundreds of times and turning
    # a table into an array each time took most of the run.
    values = rows[inputs].to_numpy(dtype=float)
    error = mape_pct(actual, model.predict(values))
    random = np.random.default_rng(SHUFFLE_SEED)
    growth = []
    for input_set in sets:
        columns = [inputs.index(column) for column in input_set.columns]
        shuffled_errors = []
        for _ in range(SHUFFLES_PER_FOLD):
            # One order for all of the set's columns, so each hour takes another hour's values
            # whole. Shuffled separately, columns that carry the same information would be
            # broken apart from each other as well, which is not what is being measured.
            order = random.permutation(len(values))
            shuffled = values.copy()
            shuffled[:, columns] = values[order][:, columns]
            shuffled_errors.append(mape_pct(actual, model.predict(shuffled)))
        growth.append(float(np.mean(shuffled_errors)) - error)
    return growth


def analyse(features: pd.DataFrame, region: Region) -> tuple[pd.DataFrame, pd.DataFrame]:
    """LightGBM's importance and the shuffle results, from one model per validation fold."""
    inputs = model_inputs(region)
    folds = validation_folds(features)
    models = [fit(fold.train, inputs) for fold in folds]
    sets = input_sets(region)
    growth = pd.DataFrame(
        {
            "kind": [input_set.kind for input_set in sets],
            "shuffled": [input_set.name for input_set in sets],
            "inputs": [len(input_set.columns) for input_set in sets],
            **{
                fold.name: shuffled_error_growth(model, fold, sets)
                for model, fold in zip(models, folds, strict=True)
            },
        }
    )
    growth["mean"] = growth[[fold.name for fold in folds]].mean(axis=1)
    return lightgbm_importance(models), growth


def together_and_one_at_a_time(growth: pd.DataFrame, region: Region) -> pd.DataFrame:
    """For each group: its error growth shuffled together, beside the sum of its inputs' own."""
    alone = growth[growth["kind"] == SINGLE_INPUT].set_index("shuffled")["mean"]
    together = growth[growth["kind"] == GROUP].set_index("shuffled")["mean"]
    return pd.DataFrame(
        {
            "inputs": {name: len(columns) for name, columns in feature_groups(region).items()},
            "together": together,
            "one_at_a_time_summed": {
                name: alone[columns].sum() for name, columns in feature_groups(region).items()
            },
        }
    ).rename_axis("group")


def as_text(table: pd.DataFrame) -> str:
    return table.to_string(float_format=lambda value: f"{value:.2f}")


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--top", type=int, default=10, help="how many single inputs to list (default: 10)"
    )
    args = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    region = current_region()
    importance, growth = analyse(load_features(region, DEFAULT_WEATHER_SOURCE), region)

    by_group = pd.DataFrame(
        {name: importance.loc[columns].sum() for name, columns in feature_groups(region).items()}
    ).T.rename_axis("group")
    logger.info("LightGBM's own importance: share (%) of splits and of error reduction (gain)")
    logger.info("%s\n", as_text(by_group))
    logger.info("%s\n", as_text(importance.sort_values("gain_pct", ascending=False).head(args.top)))

    logger.info("Growth in validation MAPE (points) when inputs are shuffled together")
    for kind in (GROUP, STATION, WEATHER_VARIABLE):
        chosen = growth[growth["kind"] == kind].drop(columns="kind")
        logger.info("%s\n", as_text(chosen.rename(columns={"shuffled": kind}).set_index(kind)))
    single = growth[growth["kind"] == SINGLE_INPUT].drop(columns=["kind", "inputs"])
    ranked = single.sort_values("mean", ascending=False).set_index("shuffled")
    logger.info("%s\n", as_text(ranked.head(args.top).rename_axis(SINGLE_INPUT)))

    logger.info("A group shuffled together, beside its inputs shuffled one at a time and summed")
    logger.info("%s", as_text(together_and_one_at_a_time(growth, region)))


if __name__ == "__main__":
    main()
