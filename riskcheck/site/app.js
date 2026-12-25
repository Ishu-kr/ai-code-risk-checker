import { diffLines } from "https://cdn.jsdelivr.net/npm/diff@10.0.1/+esm";
import { examples } from "./examples.js";
import { simplify } from "./simplify.js";

const form = document.querySelector("#form");
const input = document.querySelector("#input");
const submit = form.querySelector("[type=submit]");
const status = document.querySelector("#status");
const results = document.querySelector("#results");

const about = fetch("/api/about").then((answer) => answer.json());

// Everything is added as text, never as HTML, because the code comes from strangers.
function make(tag, options = {}, ...children) {
  const node = Object.assign(document.createElement(tag), options);
  node.append(...children.flat().filter((child) => child !== null));
  return node;
}

/** Shows `names in backticks` as code. */
function message(text) {
  return text.split("`").map((part, index) => (index % 2 ? make("code", {}, part) : part));
}

function plural(count, word) {
  return `${count.toLocaleString()} ${word}${count === 1 ? "" : "s"}`;
}

function panel(title, ...children) {
  return make("section", { className: "panel" }, make("h2", {}, title), ...children);
}

function icon(level) {
  const shapes = {
    low: "M12 2a10 10 0 100 20 10 10 0 000-20zm-1.2 14.4l-4-4 1.5-1.5 2.5 2.5 5-5 1.5 1.5z",
    medium: "M12 2a10 10 0 100 20 10 10 0 000-20zm-1.1 5h2.2v6.5h-2.2zm0 8h2.2v2.2h-2.2z",
    high: "M12 2L1 21h22zm-1.1 7h2.2v6h-2.2zm0 7.3h2.2v2.2h-2.2z",
  };
  const space = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(space, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(space, "path");
  path.setAttribute("d", shapes[level]);
  path.setAttribute("fill", "var(--severity)");
  path.setAttribute("fill-rule", "evenodd");
  svg.append(path);
  return svg;
}

function showRisk(risk, note) {
  const name = { low: "Lower risk", medium: "Medium risk", high: "High risk" }[risk.level];
  const section = make("section", { className: "panel" });
  section.dataset.level = risk.level;

  const fill = make("div", { className: "fill" });
  fill.style.width = `${risk.percentile}%`;
  const meter = make("div", { className: "meter" }, make("div", { className: "track" }, fill));
  meter.setAttribute("role", "meter");
  meter.setAttribute("aria-label", "Risk compared with other AI-written changes");
  meter.setAttribute("aria-valuemin", 0);
  meter.setAttribute("aria-valuemax", 100);
  meter.setAttribute("aria-valuenow", risk.percentile);

  const limits = ["low", "medium", "high"].map((level) =>
    make("span", { className: level === risk.level ? "here" : "" }, level[0].toUpperCase() + level.slice(1)),
  );
  section.append(
    make("h2", { className: "level" }, icon(risk.level), name),
    make(
      "p",
      {},
      `Riskier than ${risk.percentile}% of the AI-written changes we studied. ` +
        `About ${Math.round(risk.needed_fixing * 100)} in 100 changes at this level later needed a fix.`,
    ),
    meter,
    make("div", { className: "limits" }, limits),
  );
  if (risk.reasons.length) {
    section.append(
      make("h3", {}, "What raised the score"),
      make("ul", {}, risk.reasons.map((reason) => make("li", {}, reason))),
    );
  }
  if (note) section.append(make("p", { className: "quiet" }, note));
  return section;
}

function showFiles(result) {
  const files = result.files.map((file) =>
    make(
      "li",
      {},
      make("span", { className: "path" }, file.path),
      make("span", { className: "counts" }, `+${file.added.toLocaleString()} −${file.removed.toLocaleString()}`),
      file.spots.length
        ? make("ul", { className: "spots" }, file.spots.map((spot) =>
            make("li", {}, `Line ${spot.line}: ${spot.message}`, make("pre", {}, spot.code))))
        : null,
    ),
  );
  const intro = result.risk
    ? `Files in the order worth reviewing, riskiest first.${result.other_files ? ` ${plural(result.other_files, "test, docs or settings file")} not listed.` : ""}`
    : "Lines that deserve a closer look.";
  const shown = result.risk ? files : files.filter((_, index) => result.files[index].spots.length);
  return panel(
    "Check these first",
    shown.length
      ? [make("p", { className: "quiet" }, intro), make("ul", { className: "findings" }, shown)]
      : make("p", {}, "No lines stood out."),
  );
}

function installHint(suggestion) {
  const isPython = suggestion.path.endsWith(".py");
  if (suggestion.builtin) return isPython ? "Comes with Python." : "Built into JavaScript.";
  return isPython ? `Install: pip install ${suggestion.use}` : `Install: npm install ${suggestion.use}`;
}

function showLibraries(suggestions) {
  if (!suggestions.length) {
    return panel("Use a library instead", make("p", {}, "No hand-written code found that a library already covers."));
  }
  const items = suggestions.map((suggestion) =>
    make(
      "li",
      {},
      make("h3", {}, "Use ", make("code", {}, suggestion.use), ` instead of ${plural(suggestion.lines_replaced, "line")}`),
      make("p", { className: "place" }, `${suggestion.path}, lines ${suggestion.line}–${suggestion.end_line}`),
      make("p", {}, message(suggestion.message), " ", installHint(suggestion)),
      make("pre", {}, suggestion.example),
    ),
  );
  return panel("Use a library instead", make("ul", { className: "findings" }, items));
}

function showReadability(result) {
  const notes = result.notes.map((note) =>
    make("li", {}, make("span", { className: "place" }, `${note.path}, line ${note.line}`), make("br"), message(note.message)),
  );
  const section = panel("Make it easier to read");
  if (notes.length) section.append(make("ul", { className: "findings" }, notes));
  for (const cleanup of result.cleanups) section.append(simplerVersion(cleanup));
  if (!notes.length && !result.cleanups.length) {
    section.append(make("p", {}, "Nothing to suggest. This part covers Python; other languages are not covered yet."));
  }
  return section;
}

function simplerVersion(cleanup) {
  const button = make("button", { className: "second", type: "button" }, "Show a simpler version");
  const box = make("div", { className: "cleanup" }, make("h3", {}, cleanup.path), button);
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = "Loading the clean-up tool (first time only)…";
    try {
      const { ruff_settings: settings } = await about;
      const simpler = await simplify(cleanup.after, settings);
      button.replaceWith(...comparison(cleanup, simpler));
    } catch (error) {
      console.error(error);
      button.disabled = false;
      button.textContent = "The clean-up tool could not load. Try again";
    }
  });
  return box;
}

function comparison(cleanup, simpler) {
  if (simpler === cleanup.before) return [make("p", {}, "This file is already clean.")];
  const changes = diffLines(cleanup.before, simpler);
  const count = (kind) => changes.filter((part) => part[kind]).reduce((total, part) => total + part.count, 0);
  const rows = changes.flatMap((part, index) => showPart(part, index === 0, index === changes.length - 1));
  const copy = make("button", { className: "second", type: "button" }, "Copy the simpler code");
  copy.addEventListener("click", async () => {
    await navigator.clipboard.writeText(simpler);
    copy.textContent = "Copied";
  });
  const comments = cleanup.comments_removed
    ? ` ${plural(cleanup.comments_removed, "comment")} only repeated the code and ${cleanup.comments_removed === 1 ? "was" : "were"} removed.`
    : "";
  return [
    make("p", {}, `${plural(count("removed"), "line")} replaced by ${count("added").toLocaleString()}.${comments} It still does the same thing.`),
    make("div", { className: "diff", tabIndex: 0 }, make("pre", {}, rows)),
    copy,
  ];
}

/** Unchanged stretches are shortened so the differences are easy to see. */
function showPart(part, isFirst, isLast) {
  const lines = part.value.replace(/\n$/, "").split("\n");
  const row = (text, kind = "") => make("div", { className: kind }, text || " ");
  if (part.added) return lines.map((line) => row(`+ ${line}`, "added"));
  if (part.removed) return lines.map((line) => row(`- ${line}`, "removed"));
  const before = isFirst ? 0 : 3;
  const after = isLast ? 0 : 3;
  if (lines.length <= before + after + 1) return lines.map((line) => row(`  ${line}`));
  return [
    ...lines.slice(0, before).map((line) => row(`  ${line}`)),
    row(`  … ${plural(lines.length - before - after, "unchanged line")}`, "skipped"),
    ...lines.slice(lines.length - after).map((line) => row(`  ${line}`)),
  ];
}

function showResults(result) {
  const parts = [];
  if (result.title) {
    parts.push(make("p", { className: "title" }, make("a", { href: result.link }, result.title)));
  }
  if (result.risk) {
    parts.push(showRisk(result.risk, result.score_note));
  } else {
    const reason = result.kind === "code"
      ? "The risk score needs a change to look at. Paste a pull request link or a diff to get one."
      : "This change has no product code in it, so there is nothing to score.";
    parts.push(make("p", { className: "quiet title" }, reason));
  }
  if (result.files.length) parts.push(showFiles(result));
  parts.push(showLibraries(result.libraries), showReadability(result));
  results.replaceChildren(...parts);
  results.hidden = false;
  results.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}

function say(text, isProblem = false) {
  status.textContent = text;
  status.classList.toggle("problem", isProblem);
}

async function check() {
  const text = input.value;
  if (!text.trim()) {
    say("Paste something to check first.", true);
    input.focus();
    return;
  }
  submit.disabled = true;
  results.hidden = true;
  say(text.trim().startsWith("http") ? "Downloading the pull request and checking it…" : "Checking…");
  try {
    const answer = await fetch("/api/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    const result = await answer.json().catch(() => ({}));
    if (!answer.ok) {
      const known = typeof result.detail === "string" ? result.detail : "That could not be checked. It may be too large.";
      say(known, true);
      return;
    }
    say("");
    showResults(result);
  } catch {
    say("The checker could not be reached. Check your connection and try again.", true);
  } finally {
    submit.disabled = false;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  check();
});

form.addEventListener("click", (event) => {
  const kind = event.target.dataset?.example;
  if (!kind) return;
  input.value = examples[kind];
  check();
});

about.then(({ results: test }) => {
  const share = (value) => `${Math.round(value * 100)}%`;
  const { model, model_likely_range: range, biggest_changes_first: biggest } = test.on_unseen_projects;
  const level = Object.fromEntries(test.risk_levels.map(({ level, needed_fixing }) => [level, share(needed_fixing)]));
  const [low, high] = range.found_by_checking_riskiest_20_percent.map(share);
  document.querySelector("[data-fact=changes]").textContent = test.changes.toLocaleString();
  document.querySelector("#accuracy").textContent =
    `We tested it on projects it had never seen. Changes marked high risk later needed a fix ${level.high} of the time, ` +
    `against ${level.low} for changes marked low. Checking only the high-risk ones, 20% of all changes, finds ` +
    `${share(model.found_by_checking_riskiest_20_percent)} of those that needed a fix (likely range ${low} to ${high}). ` +
    `Checking the biggest 20% of changes instead finds ${share(biggest.found_by_checking_riskiest_20_percent)}.`;
});
