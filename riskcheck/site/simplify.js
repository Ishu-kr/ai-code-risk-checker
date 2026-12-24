// Applies Ruff's safe clean-up rules and formatting to Python code, in the browser.

const RUFF = "https://cdn.jsdelivr.net/npm/@astral-sh/ruff-wasm-web@0.17.8/ruff_wasm.js";
const MAX_ROUNDS = 20;

let loading;

function loadRuff(settings) {
  loading ??= (async () => {
    const { default: start, Workspace, PositionEncoding } = await import(RUFF);
    await start();
    return new Workspace(settings, PositionEncoding.Utf16);
  })();
  loading.catch(() => (loading = undefined)); // allow another try if the download failed
  return loading;
}

export async function simplify(code, settings) {
  const ruff = await loadRuff(settings);
  let current = code;
  // One fix can make room for another, so repeat until nothing is left to do.
  for (let round = 0; round < MAX_ROUNDS; round++) {
    const next = applyFixes(current, ruff.check(current));
    if (next === current) break;
    current = next;
  }
  return ruff.format(current);
}

function applyFixes(code, problems) {
  const lineStarts = [0];
  for (let i = 0; i < code.length; i++) if (code[i] === "\n") lineStarts.push(i + 1);
  const offset = ({ row, column }) => lineStarts[row - 1] + column - 1;

  const fixes = problems
    .filter((problem) => problem.fix)
    .map((problem) =>
      problem.fix.edits
        .map((edit) => ({ from: offset(edit.location), to: offset(edit.end_location), text: edit.content ?? "" }))
        .sort((a, b) => a.from - b.from),
    )
    .sort((a, b) => a[0].from - b[0].from);

  let result = "";
  let done = 0;
  for (const edits of fixes) {
    if (edits[0].from < done) continue; // overlaps the previous fix; the next round will handle it
    for (const { from, to, text } of edits) {
      result += code.slice(done, from) + text;
      done = to;
    }
  }
  return result + code.slice(done);
}
