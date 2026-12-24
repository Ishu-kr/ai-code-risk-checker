"""Step 4: does the app list the right file first?

For changes that later needed a fix, we know which files the fix touched. This
checks how often the first file the app would list is one of them.

Usage: python training/check_file_order.py <work folder> <changes.parquet> <results .json>
"""

import json
import sys
from pathlib import Path

import pandas as pd
from sklearn.model_selection import GroupKFold

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskcheck.changes import Change
from riskcheck.features import is_product_code, measure
from training.aidev import read_code_changes
from training.train import NOT_FEATURES, fit


def files_in_fixed_changes(table: pd.DataFrame, code: Path) -> pd.DataFrame:
    """One row per code file, for fixed changes that touched at least two."""
    chosen = table[(table.needed_fixing == 1) & (table.code_files >= 2) & (table.fixed_files != "[]")]
    rows = []
    for project, group in chosen.groupby("project"):
        changes = read_code_changes(code, project)
        for change in group.itertuples():
            fixed = set(json.loads(change.fixed_files))
            for file in filter(is_product_code, changes[change.pr_id]):
                numbers = measure(Change([file]))
                rows.append({"change": change.pr_id, "project": project, "fixed": file.path in fixed, "size": file.size, **numbers})
    files = pd.DataFrame(rows)
    return files[files.groupby("change").fixed.transform("any")].reset_index(drop=True)


def main() -> None:
    work, table, results_path = Path(sys.argv[1]), pd.read_parquet(sys.argv[2]), Path(sys.argv[3])
    features = [column for column in table.columns if column not in NOT_FEATURES]
    files = files_in_fixed_changes(table, work / "code_by_project")
    files["score"] = 0.0
    for train, test in GroupKFold(5).split(table, groups=table.project):  # never score a project the model has seen
        rows = files.project.isin(set(table.project.iloc[test]))
        files.loc[rows, "score"] = fit(table.iloc[train], features).predict(files.loc[rows, features], raw_score=True)

    def first_file_was_fixed(column: str) -> float:
        return round(float(files.loc[files.groupby("change")[column].idxmax()].fixed.mean()), 3)

    results = json.loads(results_path.read_text(encoding="utf-8"))
    results["first_file_listed_needed_the_fix"] = {
        "changes": int(files.change.nunique()),
        "model": first_file_was_fixed("score"),
        "biggest_change_first": first_file_was_fixed("size"),
        "random_file": round(float(files.groupby("change").fixed.mean().mean()), 3),
    }
    results_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(results["first_file_listed_needed_the_fix"])


if __name__ == "__main__":
    main()
