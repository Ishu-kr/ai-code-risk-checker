"""Step 1: find out what happened to each AI-written change after it was merged.

For every pull request we read the project's later history and ask two questions:
  1. Was the change reverted?
  2. Did a later "fix" commit delete or rewrite lines that the change had added?

A yes to either marks the change as "needed fixing". Each project's history is
cloned without file contents, read, and deleted again, so little disk is used.

Usage: python training/label_outcomes.py <aidev folder> <output folder> [--only N]
"""

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from riskcheck.changes import FileChange
from riskcheck.features import files_with_history
from riskcheck.history import PastCommit, is_fix, measure_history
from training.aidev import choose_changes, file_name, read_code_changes, split_by_project

HISTORY_STARTS = "2024-09-20"  # far enough back to see what happened before the first changes
DAYS_TO_WATCH = 30
MAX_FILES_IN_A_FIX = 30  # bigger commits are clean-ups, not targeted fixes

REVERTED_COMMIT = re.compile(r"This reverts commit ([0-9a-f]{7,40})", re.IGNORECASE)
SOURCE_TYPES = [
    *("py", "js", "jsx", "ts", "tsx", "mjs", "vue", "svelte", "go", "java", "kt", "cs", "rs", "rb", "php"),
    *("c", "cc", "cpp", "h", "hpp", "swift", "scala", "dart", "ex", "sql", "sh"),
]
SOURCE_FILE = re.compile(rf"\.({'|'.join(SOURCE_TYPES)})$", re.IGNORECASE)
IGNORED_LINE = re.compile(r"(import|from|using|package|#include|const .* = require)\b|//|#|\*|/\*|--|</")
NO_FILE = "0" * 40  # git's id for "this file did not exist"


def git(folder: Path, *args: str, stdin: str = "", timeout: int = 600) -> str:
    # An empty credential helper keeps this anonymous and stops sign-in pop-ups.
    command = ["git", "-C", str(folder), "-c", "credential.helper=", "-c", "core.quotepath=off", *args]
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    done = subprocess.run(command, input=stdin.encode(), capture_output=True, timeout=timeout, env=environment, check=False)
    if done.returncode:
        raise RuntimeError(done.stderr.decode("utf-8", "replace").strip()[-300:])
    return done.stdout.decode("utf-8", "replace")


def clone_history(project: str, folder: Path) -> None:
    folder.mkdir(parents=True)
    options = ["--quiet", "--filter=blob:none", "--no-checkout", "--single-branch", "--no-tags"]
    git(folder, "clone", *options, f"--shallow-since={HISTORY_STARTS}", f"https://github.com/{project}.git", ".")


def read_history(folder: Path) -> list[dict]:
    log = git(folder, "log", "--no-merges", "--no-renames", "--name-only", "--format=%x1e%H%x1f%ct%x1f%an%x1f%s%x1f%b%x1f")
    commits = []
    for record in log.split("\x1e")[1:]:
        sha, when, author, subject, body, files = record.split("\x1f", 5)
        changed = set(files.split("\n")) - {""}
        commits.append({"sha": sha, "time": int(when), "author": author, "subject": subject, "body": body, "files": changed})
    return commits


def download_contents(folder: Path, shas: list[str]) -> None:
    """Fetch every file version these commits touched in one request.

    Without this, git makes a separate request per commit, which is far slower.
    """
    changed = git(folder, "diff-tree", "--stdin", "-r", "--no-renames", "--no-commit-id", stdin="\n".join(shas) + "\n")
    versions = set()
    for line in changed.splitlines():
        details, _, path = line.partition("\t")
        if SOURCE_FILE.search(path) and "160000" not in details:  # 160000 marks a submodule, not a file
            versions.update(details.split()[2:4])
    versions.discard(NO_FILE)
    if versions:
        options = ["--quiet", "--no-tags", "--no-write-fetch-head", "--recurse-submodules=no", "--filter=blob:none"]
        ids = "\n".join(sorted(versions)) + "\n"
        git(folder, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "origin", *options, "--stdin", stdin=ids)


def removed_lines_by_file(folder: Path, shas: list[str]) -> dict[str, dict[str, set[str]]]:
    """For each fix commit: which lines did it delete or rewrite, per file?"""
    if not shas:
        return {}
    download_contents(folder, shas)
    result, sha, path = {}, None, None
    only_source = [f"*.{kind}" for kind in SOURCE_TYPES]
    options = ["--format=%x1e%H", "-U0", "--no-color", "--no-ext-diff", "--no-renames"]
    for start in range(0, len(shas), 300):  # Windows limits how long a command can be
        text = git(folder, "show", *options, *shas[start : start + 300], "--", *only_source)
        for line in text.split("\n"):
            if line.startswith("\x1e"):
                sha = line[1:].strip()
                result[sha] = defaultdict(set)
            elif line.startswith("--- "):
                path = line[6:] if line.startswith("--- a/") else None
            elif line.startswith("-") and path and sha:
                result[sha][path].add(line[1:].strip())
    return result


def is_meaningful(line: str) -> bool:
    """Skip lines that match by accident: imports, comments, brackets and closing tags."""
    text = line.strip()
    return len(text) >= 10 and not IGNORED_LINE.match(text) and len(re.findall(r"\w{2,}", text)) >= 2


def fixed_lines(commit: dict, source: dict[str, FileChange], removed: dict[str, set[str]]) -> dict | None:
    """Lines the change added that this fix commit later deleted or rewrote."""
    files = {}
    for path in commit["files"] & source.keys():
        mine = {line.strip() for line in source[path].added if is_meaningful(line)}
        if hits := mine & removed.get(path, set()):
            files[path] = {"count": len(hits), "examples": sorted(hits, key=len, reverse=True)[:2]}
    return {"sha": commit["sha"], "subject": commit["subject"][:150], "files": files} if files else None


def find_reverts(commits: list[dict]) -> list[dict]:
    found = []
    for commit in commits:
        text = f"{commit['subject']}\n{commit['body']}"
        is_revert = commit["subject"].lower().startswith("revert") or REVERTED_COMMIT.search(text)
        if is_revert and not commit["subject"].lower().startswith("reapply"):
            found.append({**commit, "reverted_shas": REVERTED_COMMIT.findall(text)})
    return found


def was_reverted(pr, reverts: list[dict]) -> bool:
    deadline = pr.merged_time + 3 * DAYS_TO_WATCH * 86400
    title = (pr.title or "").strip().lower()
    for revert in reverts:
        if not pr.merged_time < revert["time"] <= deadline:
            continue
        subject = revert["subject"].lower()
        # GitHub adds the revert's own number at the end, as "(#123)"; ignore that one.
        mentions_number = re.search(rf"#{pr.number}\b", subject.rsplit("(#", 1)[0])
        mentions_title = len(title) > 15 and f'revert "{title}' in subject
        names_commit = any(pr.merge_sha.startswith(sha) for sha in revert["reverted_shas"])
        if names_commit or mentions_number or mentions_title:
            return True
    return False


def label_changes(folder: Path, prs: pd.DataFrame, changes: dict, commits: list[dict]) -> list[dict]:
    reverts = find_reverts(commits)
    fixes = [commit for commit in commits if is_fix(commit["subject"]) and len(commit["files"]) <= MAX_FILES_IN_A_FIX]
    candidates = {}
    for pr in prs.itertuples():
        source = {f.path: f for f in changes.get(pr.id, []) if SOURCE_FILE.search(f.path)}
        deadline = pr.merged_time + DAYS_TO_WATCH * 86400
        later = [
            commit
            for commit in fixes
            if pr.merged_time < commit["time"] <= deadline
            and commit["sha"] != pr.merge_sha
            and f"(#{pr.number})" not in commit["subject"]
            and not commit["files"].isdisjoint(source)
        ]
        candidates[pr.id] = source, later
    removed = removed_lines_by_file(folder, sorted({c["sha"] for _, later in candidates.values() for c in later}))

    rows = []
    on_main_branch = set(git(folder, "rev-list", "HEAD").split())
    past = defaultdict(list)
    for commit in commits:
        for path in commit["files"]:
            past[path].append(commit)
    for pr in prs.itertuples():
        if pr.id not in changes or pr.merge_sha not in on_main_branch:
            continue  # merged somewhere else, so this history cannot tell what happened to it
        source, later = candidates[pr.id]
        evidence = [match for c in later if (match := fixed_lines(c, source, removed.get(c["sha"], {})))]
        rows.append(
            {
                "pr_id": int(pr.id),
                "project": pr.project,
                "number": int(pr.number),
                "agent": pr.agent,
                "merged_time": int(pr.merged_time),
                "has_source": bool(source),
                "reverted": was_reverted(pr, reverts),
                "fixed": bool(evidence),
                "evidence": evidence,
                "history": history_before(pr, changes[pr.id], past),
            }
        )
    return rows


def history_before(pr, files: list[FileChange], past: dict[str, list[dict]]) -> dict[str, float]:
    """The same measurements the live app takes, using only what was known when the change was opened."""
    own = set(pr.own_commits)
    known = [
        [PastCommit(c["time"], c["subject"], c["author"]) for c in past[path] if c["sha"] not in own and c["sha"] != pr.merge_sha]
        for path in files_with_history(files)
    ]
    return measure_history(known, pr.created_time)


def label_project(project: str, prs: pd.DataFrame, code: Path, work: Path, out: Path) -> dict:
    target = out / f"{file_name(project)}.jsonl"
    if target.exists():
        return {"project": project, "status": "already done"}
    folder = work / file_name(project)
    started = time.time()
    try:
        delete_folder(folder)
        clone_history(project, folder)
        cloned = time.time()
        rows = label_changes(folder, prs, read_code_changes(code, project), read_history(folder))
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        return {"project": project, "status": f"skipped: {str(error)[:200]}"}
    finally:
        delete_folder(folder)
    target.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return {
        "project": project,
        "status": "ok",
        "changes": len(rows),
        "not_on_main_branch": len(prs) - len(rows),
        "needed_fixing": sum(row["reverted"] or row["fixed"] for row in rows),
        "clone_seconds": round(cloned - started),
        "total_seconds": round(time.time() - started),
    }


def delete_folder(folder: Path) -> None:
    def allow_and_retry(function, path, _error):  # git marks its files read-only on Windows
        os.chmod(path, stat.S_IWRITE)
        function(path)

    if folder.exists():
        shutil.rmtree(folder, onexc=allow_and_retry)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--only", type=int, help="label just N projects, to try things out")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    prs = choose_changes(args.data)
    code = args.out.parent / "code_by_project"
    split_by_project(args.data, prs, code)
    projects = prs.project.value_counts()
    if args.only:
        projects = projects.iloc[:: max(1, len(projects) // args.only)].head(args.only)
    prs = prs[prs.project.isin(projects.index)]
    print(f"{len(prs)} merged AI-written changes in {len(projects)} projects", flush=True)

    with ThreadPoolExecutor(args.workers) as pool:
        jobs = [pool.submit(label_project, name, group, code, args.out / "clones", args.out) for name, group in prs.groupby("project")]
        for number, job in enumerate(as_completed(jobs), 1):
            print(number, json.dumps(job.result()), flush=True)


if __name__ == "__main__":
    main()
