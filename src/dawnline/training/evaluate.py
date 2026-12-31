"""Score forecasts against actual demand, starting with the two baselines a model must beat."""

import logging

import numpy as np
import pandas as pd

from dawnline.config import current_region
from dawnline.features.build import OPERATOR_FORECAST, SEASONAL_NAIVE, TARGET, features_path
from dawnline.training.split import held_out_fold, validation_folds

logger = logging.getLogger(__name__)

# docs/PLAN.md section 2: a model is worth having only if it beats the forecast that costs
# nothing, and it is measured against the one the grid operator publishes.
BASELINES = {
    "same hour last week": SEASONAL_NAIVE,
    "operator": OPERATOR_FORECAST,
}


def mape_pct(actual: pd.Series, forecast: pd.Series | np.ndarray) -> float:
    """Mean absolute percentage error (%) of a forecast against actual demand, both in MW."""
    # The data checks keep demand far above zero, where a percentage error breaks down.
    return float(((forecast - actual).abs() / actual).mean() * 100)


def score_forecasts(rows: pd.DataFrame, forecast_columns: dict[str, str]) -> pd.DataFrame:
    """One row per forecast: MAPE (%), mean absolute error (MW) and bias (%), on the same hours."""
    # An hour that any forecast lacks is left out for all of them. Otherwise each would be
    # scored on different hours and the numbers could not be compared.
    scored = rows.dropna(subset=[TARGET, *forecast_columns.values()])
    actual = scored[TARGET]
    results = []
    for name, column in forecast_columns.items():
        error = scored[column] - actual
        results.append(
            {
                "forecast": name,
                "hours": len(scored),
                "hours_left_out": len(rows) - len(scored),
                "mape_pct": mape_pct(actual, scored[column]),
                "mae_mw": float(error.abs().mean()),
                # Above zero: the forecast is too high on average. MAPE cannot show this.
                "bias_pct": float((error / actual).mean() * 100),
            }
        )
    return pd.DataFrame(results)


def baseline_scores(features: pd.DataFrame) -> pd.DataFrame:
    """The baselines' scores for each validation quarter and for the held-out year."""
    folds = [*validation_folds(features), held_out_fold(features)]
    scores = [score_forecasts(fold.score, BASELINES).assign(period=fold.name) for fold in folds]
    return pd.concat(scores, ignore_index=True).set_index(["period", "forecast"]).reset_index()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    path = features_path(current_region())
    if not path.exists():
        raise SystemExit(
            f"error: {path} not found. Build it first: uv run python -m dawnline.features.build"
        )
    scores = baseline_scores(pd.read_parquet(path))
    logger.info("%s", scores.to_string(index=False, float_format=lambda value: f"{value:.2f}"))


if __name__ == "__main__":
    main()
