"""Step 3: train the risk model, test it honestly, and save it for the app.

The model is always scored on projects it has never seen, because that is what
happens when someone new uses the app. It is compared with the simplest rule a
reviewer could follow: look at the biggest changes first.

Usage: python training/train.py <changes.parquet> <model .json> <results .json>
"""

import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskcheck.history import UNKNOWN

NOT_FEATURES = ["pr_id", "project", "agent", "merged_time", "needed_fixing", "reverted", "fixed_files"]
SETTINGS = {
    "objective": "binary",
    "learning_rate": 0.03,
    "num_leaves": 8,
    "min_child_samples": 60,
    "feature_fraction": 0.5,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 10.0,
    "verbosity": -1,
    "seed": 7,
    "num_threads": 1,  # more threads are slower on this much data
}
ROUNDS = 150
HIGH_RISK = 0.2  # the app calls the riskiest 20% "high risk"


def without_some_history(table: pd.DataFrame) -> pd.DataFrame:
    """Hide the file history now and then, so the model also copes with a pasted diff that has none."""
    blanked = table.sample(frac=0.3, random_state=7).copy()
    blanked[list(UNKNOWN)] = np.nan
    return pd.concat([table, blanked], ignore_index=True)


def fit(table: pd.DataFrame, features: list[str]) -> lgb.Booster:
    table = without_some_history(table)
    # Give each project a similar say, so one very active project does not dominate.
    weight = 1 / np.sqrt(table.project.map(table.project.value_counts()))
    return lgb.train(SETTINGS, lgb.Dataset(table[features], table.needed_fixing, weight=weight), ROUNDS)


def scores_on_unseen_projects(table: pd.DataFrame, features: list[str], repeats: int = 3) -> np.ndarray:
    """Score every change with models that never saw its project."""
    total = np.zeros(len(table))
    for repeat in range(repeats):
        folds = StratifiedGroupKFold(5, shuffle=True, random_state=repeat)
        for train, test in folds.split(table, table.needed_fixing, table.project):
            total[test] += fit(table.iloc[train], features).predict(table.iloc[test][features], raw_score=True)
    return total / repeats


def size(table: pd.DataFrame) -> np.ndarray:
    return (table.lines_added + table.lines_removed).to_numpy(dtype=float)


def measure_quality(bad: np.ndarray, score: np.ndarray) -> dict[str, float]:
    riskiest = np.argsort(-score, kind="stable")[: round(len(bad) * HIGH_RISK)]
    return {
        "auc": round(float(roc_auc_score(bad, score)), 3),  # 0.5 is guessing, 1 is perfect
        "found_by_checking_riskiest_20_percent": round(float(bad[riskiest].sum() / bad.sum()), 3),
        "share_of_those_that_needed_fixing": round(float(bad[riskiest].mean()), 3),
    }


def found_by_share_checked(bad: np.ndarray, score: np.ndarray) -> list[float]:
    """The share of changes needing a fix that you find by checking the riskiest 5%, 10%, 15% ... 100% of all changes."""
    found = np.cumsum(bad[np.argsort(-score, kind="stable")]) / bad.sum()
    return [round(float(found[round(len(bad) * percent / 100) - 1]), 3) for percent in range(5, 101, 5)]


def found_inside_each_project(table: pd.DataFrame, score: np.ndarray) -> float:
    """The same idea, but choosing the riskiest 20% separately inside every project."""
    rows = pd.DataFrame({"project": table.project.to_numpy(), "bad": table.needed_fixing.to_numpy(), "score": score})
    groups = rows.groupby("project")
    place = groups.score.rank(ascending=False, method="first")
    checked = place <= np.maximum(1, np.round(groups.score.transform("size") * HIGH_RISK))
    return round(float(rows.bad[checked].sum() / rows.bad.sum()), 3)


def likely_ranges(table: pd.DataFrame, score: np.ndarray, rounds: int = 500) -> dict[str, list[float]]:
    """95% ranges, found by drawing the projects again at random many times."""
    bad, random = table.needed_fixing.to_numpy(), np.random.default_rng(7)
    projects = [np.flatnonzero(table.project == name) for name in table.project.unique()]
    draws = []
    for _ in range(rounds):
        rows = np.concatenate([projects[i] for i in random.integers(0, len(projects), len(projects))])
        draws.append(measure_quality(bad[rows], score[rows]))
    draws = pd.DataFrame(draws)
    return {name: [round(float(q), 3) for q in draws[name].quantile([0.025, 0.975])] for name in draws}


def test_on_later_changes(table: pd.DataFrame, features: list[str]) -> dict:
    """Train on older changes and test on newer ones, as if the app had been live."""
    cutoff = table.merged_time.quantile(0.75)
    old, new = table[table.merged_time <= cutoff], table[table.merged_time > cutoff]
    score = fit(old, features).predict(new[features], raw_score=True)
    return {"tested_on": len(new), **measure_quality(new.needed_fixing.to_numpy(), score)}


def risk_levels(table: pd.DataFrame, score: np.ndarray) -> list[dict]:
    """What really happened to the changes at each level."""
    percentile = pd.Series(score).rank(pct=True).to_numpy() * 100
    levels = []
    for level, start, end in [("low", 0, 50), ("medium", 50, 80), ("high", 80, 101)]:
        rows = table.needed_fixing[(percentile >= start) & (percentile < end)]
        levels.append({"level": level, "from": start, "needed_fixing": round(float(rows.mean()), 3)})
    return levels


def save_for_app(model: lgb.Booster, table: pd.DataFrame, features: list[str], score: np.ndarray, path: Path) -> None:
    """Write the trees as plain JSON, so the app needs no machine-learning library to run."""

    def compact(node: dict) -> list:
        if "leaf_value" in node:
            return [round(node["leaf_value"], 5)]
        # feature, limit, does a missing value go left?, average here, left branch, right branch
        here = [node["split_feature"], node["threshold"], int(node["default_left"]), round(node["internal_value"], 5)]
        return [*here, compact(node["left_child"]), compact(node["right_child"])]

    content = {
        "features": features,
        "typical": {name: round(float(table[name].median()), 3) for name in features},
        "levels": risk_levels(table, score),
        "score_at_percentile": [round(float(q), 4) for q in np.quantile(score, np.linspace(0, 1, 101))],
        "trees": [compact(tree["tree_structure"]) for tree in model.dump_model()["tree_info"]],
    }
    path.write_text(json.dumps(content, separators=(",", ":")) + "\n", encoding="utf-8")


def main() -> None:
    table = pd.read_parquet(sys.argv[1])
    features = [column for column in table.columns if column not in NOT_FEATURES]
    bad, score = table.needed_fixing.to_numpy(), scores_on_unseen_projects(table, features)
    model = fit(table, features)
    importance = pd.Series(model.feature_importance("gain"), features).sort_values(ascending=False)
    results = {
        "changes": len(table),
        "projects": int(table.project.nunique()),
        "needed_fixing": round(float(bad.mean()), 3),
        "on_unseen_projects": {
            "model": measure_quality(bad, score),
            "model_likely_range": likely_ranges(table, score),
            "biggest_changes_first": measure_quality(bad, size(table)),
        },
        "found_by_checking_riskiest_20_percent_inside_each_project": {
            "model": found_inside_each_project(table, score),
            "biggest_changes_first": found_inside_each_project(table, size(table)),
        },
        "found_by_share_checked": {
            "model": found_by_share_checked(bad, score),
            "biggest_changes_first": found_by_share_checked(bad, size(table)),
        },
        "on_newer_changes": test_on_later_changes(table, features),
        "risk_levels": risk_levels(table, score),
        "most_useful_measurements": (importance / importance.sum()).round(3).head(12).to_dict(),
    }
    save_for_app(model, table, features, score, Path(sys.argv[2]))
    Path(sys.argv[3]).write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
