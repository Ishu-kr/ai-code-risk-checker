"""Writes the results as Markdown, for the terminal and for GitHub comments."""

MARK = "<!-- ai-code-risk-checker -->"  # lets us find and update our own comment
LEVELS = {"low": "🟢 Lower risk", "medium": "🟡 Medium risk", "high": "🔴 High risk"}
SHOWN = 8


def as_markdown(result: dict) -> str:
    parts = [_risk(result["risk"]) if result["risk"] else "## Nothing to score\n\nNo product code changed."]
    if result["risk"] and result.get("score_note"):
        parts.append(result["score_note"])
    if spots := [(f["path"], spot) for f in result["files"] for spot in f["spots"]]:
        parts.append(_section("Check these lines first", [f"`{path}` line {s['line']}: {s['message']}" for path, s in spots]))
    elif result["risk"] and len(result["files"]) > 1:
        parts.append(_section("Review these files first", [f"`{f['path']}`" for f in result["files"][:3]]))
    if result["libraries"]:
        parts.append(_section("Use a library instead", [_library(s) for s in result["libraries"]]))
    if result["notes"]:
        parts.append(_section("Make it easier to read", [f"`{n['path']}` line {n['line']}: {n['message']}" for n in result["notes"]]))
    return "\n\n".join(parts)


def _risk(risk: dict) -> str:
    compared = f"Riskier than {risk['percentile']}% of the AI-written changes we studied."
    history = f"About {risk['needed_fixing']:.0%} of changes at this level later needed a fix."
    lines = [f"## {LEVELS[risk['level']]}", "", f"{compared} {history}"]
    if risk["reasons"]:
        lines += ["", "What raised the score:", *(f"- {reason}" for reason in risk["reasons"])]
    return "\n".join(lines)


def _library(suggestion: dict) -> str:
    where = f"`{suggestion['path']}` lines {suggestion['line']}–{suggestion['end_line']}"
    source = "already built in" if suggestion["builtin"] else "a library"
    return f"{where}: {suggestion['message']} Use `{suggestion['use']}` ({source})."


def _section(title: str, items: list[str]) -> str:
    more = [f"- and {len(items) - SHOWN} more"] if len(items) > SHOWN else []
    return "\n".join([f"### {title}", *(f"- {item}" for item in items[:SHOWN]), *more])
