"""Loads the AIDev dataset: real code changes written by AI tools on GitHub.

Data: Li et al., AIDev, https://huggingface.co/datasets/hao-li/AIDev (CC BY 4.0)
"""

import re
from collections import defaultdict
from pathlib import Path

import duckdb
import pandas as pd

from riskcheck.changes import FileChange, combine_commits, split_patch

MIN_CHANGES_PER_PROJECT = 8
MAX_CHANGES_PER_PROJECT = 300  # two projects would otherwise be half the data
MERGE_COMMIT = re.compile(r"^Merge (branch|remote-tracking|pull request|tag|commit)\b", re.IGNORECASE)


def choose_changes(data: Path) -> pd.DataFrame:
    """Merged pull requests from active projects, with a cap per project."""
    prs = pd.read_parquet(data / "pull_request.parquet")
    events = pd.read_parquet(data / "pr_timeline.parquet", columns=["pr_id", "event", "commit_id"])
    merges = events[events.event == "merged"].drop_duplicates("pr_id").set_index("pr_id").commit_id
    prs = prs[prs.merged_at.notna()].copy()
    prs["merge_sha"] = prs.id.map(merges)
    prs = prs[prs.merge_sha.notna()]
    prs["project"] = prs.repo_url.str.replace("https://api.github.com/repos/", "", regex=False)
    commits = pd.read_parquet(data / "pr_commits.parquet", columns=["pr_id", "sha"]).groupby("pr_id").sha.agg(list)
    prs["own_commits"] = prs.id.map(commits).apply(lambda found: found if isinstance(found, list) else [])
    for column in ("created", "merged"):
        moment = pd.to_datetime(prs[f"{column}_at"], utc=True)
        prs[f"{column}_time"] = (moment - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(seconds=1)
    counts = prs.project.value_counts()
    prs = prs[prs.project.map(counts) >= MIN_CHANGES_PER_PROJECT]
    prs = prs.sample(frac=1, random_state=7).groupby("project").head(MAX_CHANGES_PER_PROJECT)
    columns = ["id", "number", "title", "agent", "project", "merge_sha", "own_commits", "created_time", "merged_time"]
    return prs[columns].reset_index(drop=True)


def file_name(project: str) -> str:
    return project.replace("/", "__")


def split_by_project(data: Path, prs: pd.DataFrame, folder: Path) -> None:
    """Save each project's code changes separately, so little memory is needed later."""
    if folder.exists():
        return
    chosen = pd.DataFrame({"id": prs.id, "project_key": prs.project.map(file_name)})
    database = duckdb.connect()
    database.execute("SET memory_limit = '2GB'")
    database.register("chosen", chosen)
    source = (data / "pr_commit_details.parquet").as_posix()
    database.execute(
        f"""
        COPY (
            SELECT chosen.project_key, d.file_row_number AS position, d.pr_id, d.message,
                   d.filename, d.status, d.additions, d.deletions, d.patch
            FROM read_parquet('{source}', file_row_number = true) AS d
            JOIN chosen ON chosen.id = d.pr_id
            WHERE d.filename IS NOT NULL
        ) TO '{folder.as_posix()}' (FORMAT parquet, PARTITION_BY (project_key))
        """
    )


def read_code_changes(folder: Path, project: str) -> dict[int, list[FileChange]]:
    """The overall change to each file, for each pull request in one project."""
    path = folder / f"project_key={file_name(project)}"
    if not path.exists():
        return {}
    rows = pd.concat(pd.read_parquet(f) for f in sorted(path.glob("*.parquet"))).sort_values("position")
    rows = rows[~rows.message.fillna("").str.match(MERGE_COMMIT)]
    rows["patch"] = rows.patch.fillna("")  # GitHub leaves out the text of very large files
    changes = defaultdict(list)
    for (pr_id, filename), steps in rows.groupby(["pr_id", "filename"], sort=False):
        commits = []
        for step in steps.itertuples():
            added, removed = split_patch(step.patch)
            commits.append(FileChange(filename, step.status, added, removed, [], int(step.additions), int(step.deletions)))
        changes[pr_id].append(combine_commits(commits))
    return changes
