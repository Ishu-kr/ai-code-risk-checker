// Turns the server's answer into the printed report.

import { fill, make, plural, ticks, withCode } from "./dom.js";
import { circle, crossOut, draw, whenSeen } from "./ink.js";
import { simplify } from "./simplify.js";

const DIFF_LIBRARY = "https://cdn.jsdelivr.net/npm/diff@10.0.1/+esm";
const KINDS = { pull_request: "Pull request", diff: "Diff", code: "Code" };
const LEVELS = { low: "Lower risk", medium: "Medium risk", high: "High risk" };
const MOST_LISTED = 40; // the server lists no more than this many files
const SHOWN_AT_FIRST = 5; // of each list; a button brings the rest
const LONG_TITLE = 40;

/** `about` is a promise of the clean-up settings. A sample report is marked as one. */
export function report(result, about, isSample = false) {
  const parts = [score(result), checkFirst(result), libraries(result), humanise(result, about)];
  return make("article", { className: "sheet", tabIndex: -1 }, heading(result, isSample), parts);
}

/** Pasted code has no file name, so only the line is worth showing. */
function where({ kind }, path, line, end = line) {
  const lines = line === end ? `line ${line}` : `lines ${line} to ${end}`;
  return kind === "code" ? lines : `${path}, ${lines}`;
}

/** A list that starts short, so a large change does not become an endless page. */
function shortList(tag, className, items, word) {
  const list = make(tag, { className }, items.slice(0, SHOWN_AT_FIRST));
  const rest = items.slice(SHOWN_AT_FIRST);
  if (!rest.length) return list;
  const more = make("button", { className: "do more", type: "button" }, `Show ${plural(rest.length, `more ${word}`)}`);
  more.addEventListener("click", () => {
    list.append(...rest);
    more.remove();
  });
  return [list, more];
}

function fileName({ kind }, path, ...details) {
  return kind === "code" ? null : make("h4", { className: "path" }, path, ...details);
}

/** A short print-out that says what went wrong. */
export function slip(message) {
  const title = make("h2", {}, "That did not work");
  return make("article", { className: "sheet slip", tabIndex: -1 }, title, make("p", { className: "note" }, message));
}

// --- Top of the page -----------------------------------------------------------------

function heading(result, isSample) {
  const total = (name) => result.files.reduce((sum, file) => sum + file[name], 0);
  const more = result.files.length === MOST_LISTED ? "+" : "";
  const others = result.other_files ? `, and ${plural(result.other_files, "test, docs or settings file")}` : "";
  let title = result.files.length ? result.files[0].path : plural(result.other_files, "changed file");
  if (result.files.length > 1) title += ` and ${result.files.length - 1}${more} more`;
  let details = `${changed(total("added"), total("removed"))} in ${result.files.length}${more} code ${result.files.length === 1 ? "file" : "files"}${others}`;
  if (result.kind === "code") {
    title = `${plural(total("added"), "line")} of ${result.files[0].path.endsWith(".py") ? "Python" : "JavaScript"}`;
    details = "Plain code gets no risk score, because the score needs a change to look at. A pull request link or a diff gets one.";
  } else if (!result.risk) {
    details = "No product code changed, so there is nothing to score.";
  }
  const isLong = (result.title ?? title).length > LONG_TITLE;
  if (result.title) title = make("a", { href: result.link }, result.title);
  return make(
    "header",
    { className: "job" },
    make("div", {}, make("p", { className: "kind" }, isSample ? "Sample report" : KINDS[result.kind]), make("h2", { className: isLong ? "long" : "" }, title), make("p", {}, details)),
    result.risk && stamp(result.risk),
  );
}

function stamp({ level, percentile }) {
  const mark = make("p", { className: "stamp" }, LEVELS[level], make("small", {}, `riskier than ${percentile}%`));
  mark.dataset.level = level;
  return mark;
}

function changed(added, removed) {
  return `+${added.toLocaleString("en")} −${removed.toLocaleString("en")}`;
}

// --- Risk ----------------------------------------------------------------------------

function score({ risk, score_note: note }) {
  if (!risk) return null;
  const marks = ticks();
  const here = make("span", { className: "here" }, "this change");
  here.style.setProperty("--at", `${risk.percentile}%`);
  here.classList.toggle("left", risk.percentile > 55);
  const bands = ["Low", "Medium", "High"].map((name) => make("span", { className: name.toLowerCase() === risk.level ? "now" : "" }, name));
  const ruler = make("div", { className: "ruler" }, here, marks, make("span", { className: "bands" }, bands));
  ruler.dataset.level = risk.level;
  const meter = { role: "meter", "aria-label": "Risk compared with other AI-written changes", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": risk.percentile };
  Object.entries(meter).forEach(([name, value]) => ruler.setAttribute(name, value));
  whenSeen(ruler, () => fill(marks, risk.percentile));

  const reasons = risk.reasons.length
    ? make("div", {}, make("h3", {}, "What raised the score"), make("ul", { className: "reasons" }, risk.reasons.map((reason) => make("li", {}, reason))))
    : null;
  return make(
    "section",
    {},
    ruler,
    make(
      "div",
      { className: "pair" },
      make(
        "div",
        {},
        make("h3", {}, "What the score means"),
        make(
          "p",
          {},
          `Riskier than ${risk.percentile}% of the AI-written changes we studied. ` +
            `About ${Math.round(risk.needed_fixing * 100)} in 100 changes at this level later needed a fix.`,
        ),
        note ? make("p", { className: "quiet" }, note) : null,
      ),
      reasons,
    ),
  );
}

// --- Lines to check --------------------------------------------------------------------

function checkFirst(result) {
  if (!result.files.length) return null;
  const files = result.risk ? result.files : result.files.filter((file) => file.spots.length);
  const anyLines = files.some((file) => file.spots.length);
  const title = anyLines || !result.risk ? "Check these lines first" : "Review the files in this order";
  if (!files.length) return make("section", {}, make("h3", {}, title), make("p", {}, "No lines stood out."));

  const items = files.map((file) =>
    make(
      "li",
      {},
      fileName(result, file.path, make("span", {}, ` ${changed(file.added, file.removed)}`)),
      file.spots.length ? listing(file) : null,
    ),
  );
  const order = result.risk && files.length > 1 ? make("p", { className: "quiet" }, "Files are in the order worth reviewing, riskiest first.") : null;
  return make("section", {}, make("h3", {}, title), order, shortList("ol", "files", items, "file"));
}

function listing({ lines, spots }) {
  const notes = new Map(spots.map((spot) => [spot.line, spot.message]));
  const indents = lines.filter(([, text]) => text.trim()).map(([, text]) => text.search(/\S/));
  const shared = Math.min(...indents);
  let last = lines[0][0] - 1;
  const rows = lines.map(([number, text]) => {
    const skipped = number !== last + 1;
    last = number;
    return [skipped ? make("div", { className: "row gap" }, make("span", { className: "number" }, "⋮")) : null, codeRow(number, text.slice(shared), notes.get(number))];
  });
  return make("div", { className: "listing" }, rows);
}

function codeRow(number, text, note) {
  const body = make("span", { className: note ? "marked" : "" }, text.trimStart() || " ");
  const remark = note ? make("p", { className: "note" }, note) : null;
  if (remark) draw(body, circle, remark);
  const row = make("div", { className: "row" }, make("span", { className: "number" }, number), make("div", {}, make("code", {}, body), remark));
  return indented(row, text);
}

/** Lines that are too long for the screen wrap under their own start, not under the line number. */
function indented(row, text) {
  row.style.setProperty("--indent", text.match(/^\s*/)[0].replaceAll("\t", "    ").length);
  return row;
}

// --- Libraries -------------------------------------------------------------------------

function libraries(result) {
  const title = make("h3", {}, "Use a library instead");
  if (!result.libraries.length) return make("section", {}, title, make("p", {}, "No hand-written code found that a library already covers."));
  const items = result.libraries.map((suggestion) => swap(suggestion, result));
  return make("section", {}, title, shortList("ul", "swaps", items, "suggestion"));
}

function swap(suggestion, result) {
  const shown = suggestion.old_code.split("\n").length;
  const hidden = suggestion.lines_replaced - shown;
  const old = make("pre", {}, suggestion.old_code, hidden > 0 ? `\n… ${plural(hidden, "more line")}` : "");
  const crossed = make("div", { className: "crossed" }, old);
  new ResizeObserver(() => old.classList.toggle("cut", old.scrollWidth > old.clientWidth)).observe(old);
  const remark = make("p", { className: "note blue" }, withCode(suggestion.message), " ", install(suggestion));
  draw(crossed, crossOut, remark, 550);
  return make(
    "li",
    {},
    make("h4", {}, make("code", {}, suggestion.use), ` can replace ${plural(suggestion.lines_replaced, "line")}`),
    make("p", { className: "quiet place" }, where(result, suggestion.path, suggestion.line, suggestion.end_line)),
    make("div", { className: "pair" }, crossed, make("div", {}, make("pre", { className: "fresh" }, suggestion.example), remark)),
  );
}

function install({ builtin, path, use }) {
  const isPython = path.endsWith(".py");
  if (builtin) return isPython ? "It comes with Python." : "It is built into JavaScript.";
  return ["Install it with ", make("code", {}, `${isPython ? "pip" : "npm"} install ${use}`), "."];
}

// --- Easier to read ----------------------------------------------------------------------

function humanise(result, about) {
  const { notes, cleanups } = result;
  const title = make("h3", {}, "Humanise the code");
  if (!notes.length && !cleanups.length) {
    return make("section", {}, title, make("p", {}, "Nothing to suggest. This part reads Python files, and works best on new ones."));
  }
  const list = notes.map((note) =>
    make("li", {}, withCode(note.message), make("span", { className: "quiet place" }, ` ${where(result, note.path, note.line)}`)),
  );
  const files = cleanups.map((cleanup) => simpler(cleanup, result, about));
  return make("section", {}, title, list.length ? shortList("ul", "points", list, "note") : null, files.length ? shortList("div", "", files, "file") : null);
}

function simpler(cleanup, result, about) {
  const box = make("div", { className: "cleanup" }, fileName(result, cleanup.path));
  if (cleanup.simpler) {
    const place = make("div", { className: "waiting" });
    box.append(place);
    whenSeen(place, async () => place.replaceWith(...(await compare(cleanup, cleanup.simpler).catch(() => []))));
    return box;
  }
  const button = make("button", { className: "do", type: "button" }, result.kind === "code" ? "Humanise this code" : "Humanise this file");
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.textContent = "Loading the clean-up tool, first time only…";
    try {
      const { ruff_settings: settings } = await about;
      button.replaceWith(...(await compare(cleanup, await simplify(cleanup.after, settings))));
    } catch (error) {
      console.error(error);
      button.disabled = false;
      button.textContent = "The clean-up tool could not load. Try again";
    }
  });
  box.append(button);
  return box;
}

async function compare(cleanup, simplerCode) {
  if (simplerCode === cleanup.before) return [make("p", {}, "This file is already clean.")];
  const { diffLines } = await import(DIFF_LIBRARY);
  const parts = diffLines(cleanup.before, simplerCode);
  const length = (code) => code.trimEnd().split("\n").length;
  const removed = cleanup.comments_removed;
  const comments = removed ? ` ${plural(removed, "comment")} only repeated the code.` : "";
  const summary = `${plural(length(cleanup.before), "line")} became ${length(simplerCode).toLocaleString("en")}.${comments} The code still does the same thing.`;

  let order = 0;
  const rows = parts.flatMap((part, index) => partRows(part, index === 0, index === parts.length - 1)).map(([kind, text]) => {
    const row = indented(make("div", { className: `edit ${kind}` }, make("code", {}, make("span", {}, text.trimStart() || " "))), text);
    if (kind === "was" || kind === "now") row.style.setProperty("--n", Math.min(order++, 40));
    return row;
  });
  const edited = make("div", { className: "listing edits" }, rows);
  whenSeen(edited, () => requestAnimationFrame(() => edited.classList.add("inked")));

  const copy = make("button", { className: "do", type: "button" }, "Copy the simpler code");
  copy.addEventListener("click", async () => {
    await navigator.clipboard.writeText(simplerCode);
    copy.textContent = "Copied";
  });
  return [make("p", {}, summary), edited, copy];
}

/** Long stretches that stay the same are shortened, so the edits are easy to see. */
function partRows(part, isFirst, isLast) {
  const lines = part.value.replace(/\n$/, "").split("\n");
  if (part.added || part.removed) return lines.map((line) => [part.added ? "now" : "was", line]);
  const [before, after] = [isFirst ? 0 : 3, isLast ? 0 : 3];
  const hidden = lines.length - before - after;
  if (hidden <= 1) return lines.map((line) => ["", line]);
  return [
    ...lines.slice(0, before).map((line) => ["", line]),
    ["quiet", `… ${plural(hidden, "line")} stay the same`],
    ...lines.slice(lines.length - after).map((line) => ["", line]),
  ];
}
