# AI code risk checker

AI tools now write code faster than teams can review it. This app shows reviewers where to look first.

**[Try it live](https://ai-code-risk-checker.vercel.app)**. It is free and needs no sign-up.

Give it a GitHub pull request link, a diff, or some Python or JavaScript code. It tells you:

- **How risky the change is**, from a model trained on 4,591 real changes written by AI tools
- **Which files and lines to check first**, and why
- **How to make the code simpler**: it removes comments that only repeat the code and applies safe clean-ups
- **Where a library could replace hand-written code**, such as retry loops, date formatting or password storage

![A sample report: the risky lines are circled and the change is stamped High risk](docs/result.jpg)

## How well it works

"Needed a fix" means the change was later reverted, or a fix within 30 days rewrote lines it had added.
Every number below comes from projects the model had never seen.

| | This model | Checking the biggest changes first |
|---|---|---|
| Changes that needed a fix, found by checking 20% of all changes | **48%** | 36% |
| How often a flagged change really needed a fix | **45%** | 34% |
| AUC (0.5 is guessing, 1 is perfect) | **0.76** | 0.70 |
| First file listed was one the fix touched | **62%** | 58% (random: 38%) |

Changes marked low risk needed a fix 8% of the time.

**Where it is weak:** when ranking changes inside one single project, it is only slightly better than looking at the
biggest changes first (36% against 33%). All results, with likely ranges, are in
[riskcheck/results.json](riskcheck/results.json).

## How it works

1. **Data.** [AIDev](https://huggingface.co/datasets/hao-li/AIDev) lists pull requests written by Codex, Copilot,
   Cursor, Devin and Claude Code.
2. **Labels.** For each merged change, the project's git history shows whether it was reverted, or whether a later fix
   rewrote its lines ([label_outcomes.py](training/label_outcomes.py)).
3. **Model.** LightGBM learns from 38 measurements, such as size, nesting, decisions added, and how often the touched
   files were fixed in the 90 days before ([features.py](riskcheck/features.py), [history.py](riskcheck/history.py)).
4. **App.** The trained trees are saved as a 50 KB file and scored in plain Python, so the site needs no machine-learning
   library. Clean-up runs in the visitor's browser with [Ruff](https://docs.astral.sh/ruff/).

The clean-up was tested on 465 real AI-written Python files. None broke, and no function changed its inputs.

## Use it on your own pull requests

Copy [risk-check.yml](.github/workflows/risk-check.yml) into your project's `.github/workflows` folder and replace `./`
with `Ishu-kr/ai-code-risk-checker@main`. It leaves one comment on each pull request and updates it when the code
changes. It only reads the change and never runs it.

## Run it on your computer

You need [uv](https://docs.astral.sh/uv/).

```
uv run uvicorn riskcheck.web:app
```

Then open http://localhost:8000. It also works in the terminal:

```
uv run python -m riskcheck https://github.com/crewAIInc/crewAI/pull/2866
uv run python -m riskcheck my_script.py --simplify
```

Run the tests with `uv run pytest`.

To train the model again from the prepared data:

```
uv run --group training python training/train.py training/data/changes.parquet riskcheck/risk_model.json riskcheck/results.json
```

## Limits

- The score is a guide for where to spend review time, not proof that code is good or bad.
- Size counts for a lot. Half the changes it learned from touch 59 lines or fewer, and over half of those above 220 lines
  are marked high risk. If your changes are usually large, the order of files and lines tells you more than the level.
- Labels come from commit messages and changed lines, so some are wrong.
- Changes that came with tests needed a fix more often (24% against 16%), probably because well-run projects both test and
  fix more. The score uses this, but the report never lists it as a reason, because tests are not the problem.
- The training projects are popular open-source ones. Private company code may behave differently.
- Library suggestions cover Python and JavaScript or TypeScript. Clean-up covers Python only.

## Credit

Training data: Li et al., *AIDev: Studying AI Coding Agents on GitHub* (CC BY 4.0), and the public history of the
projects in it.
