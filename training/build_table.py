"""Step 2: one row per AI-written change, with its measurements and what happened to it.

Usage: python training/build_table.py <work folder> <output .parquet>
"""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskcheck.changes import Change
from riskcheck.features import is_product_code, measure
from training.aidev import read_code_changes


def rows_for_project(project: str, labels: list[dict], code: Path) -> list[dict]:
    changes = read_code_changes(code, project)
    rows = []
    for label in labels:
        files = changes.get(label["pr_id"])
        if not files or not any(is_product_code(f) for f in files):
            continue  # nothing here could need a code fix
        rows.append(
            {
                "pr_id": label["pr_id"],
                "project": project,
                "agent": label["agent"],
                "merged_time": label["merged_time"],
                "needed_fixing": int(label["fixed"] or label["reverted"]),
                "reverted": int(label["reverted"]),
                "fixed_files": json.dumps(sorted({path for e in label["evidence"] for path in e["files"]})),
                **measure(Change(files, label["history"])),
            }
        )
    return rows


def main() -> None:
    work, output = map(Path, sys.argv[1:3])
    labels = pd.concat(pd.read_json(f, lines=True) for f in (work / "labels").glob("*.jsonl") if f.stat().st_size)
    jobs = []
    with ProcessPoolExecutor(4) as pool:
        for project, group in labels.groupby("project"):
            jobs.append(pool.submit(rows_for_project, project, group.to_dict("records"), work / "code_by_project"))
        table = pd.DataFrame([row for job in jobs for row in job.result()])
    output.parent.mkdir(parents=True, exist_ok=True)
    table.sort_values(["merged_time", "pr_id"]).to_parquet(output, index=False)
    print(f"{len(table)} changes from {table.project.nunique()} projects; {table.needed_fixing.mean():.1%} needed fixing")


if __name__ == "__main__":
    main()
