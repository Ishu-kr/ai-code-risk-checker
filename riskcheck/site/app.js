import { setUpAccuracy } from "./accuracy.js";
import { make } from "./dom.js";
import { examples } from "./examples.js";
import { drawPicture, feedOut, stampDown, tearOff } from "./ink.js";
import { report, slip } from "./report.js";

const form = document.querySelector("#form");
const input = document.querySelector("#input");
const status = document.querySelector("#status");
const feed = document.querySelector("#feed");
const BLANK_PAPER = 288; // how much empty paper shows while waiting, as in style.css
const PULL_REQUEST = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+/;

const about = fetch("/api/about").then((answer) => answer.json());
about.then(({ results }) => setUpAccuracy(results));
document.querySelectorAll(".picture").forEach(drawPicture);

async function print(sheet, paperShowing = 0) {
  const stamp = sheet.querySelector(".stamp");
  stamp?.classList.add("not-yet");
  await feedOut(feed, sheet, paperShowing).catch(() => {});
  stamp?.classList.remove("not-yet");
  if (stamp) stampDown(stamp);
}

async function ask(text) {
  const answer = await fetch("/api/check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  }).catch(() => null);
  if (!answer) return { problem: "The checker could not be reached. Check your connection and try again." };
  const result = await answer.json().catch(() => ({}));
  if (answer.ok) return { result };
  return { problem: typeof result.detail === "string" ? result.detail : "That could not be checked. It may be too large." };
}

function setBusy(busy, message) {
  form.classList.toggle("busy", busy);
  form.querySelectorAll("button").forEach((button) => (button.disabled = busy));
  status.textContent = message;
}

async function check() {
  const text = input.value;
  if (!text.trim()) return input.focus();
  const isLink = PULL_REQUEST.test(text.trim());
  const message = isLink ? "Downloading the pull request and checking it…" : "Checking…";
  setBusy(true, message);
  const answer = ask(text);
  await tearOff(feed);
  feed.replaceChildren(make("div", { className: "sheet blank" }, make("p", {}, message)));
  form.querySelector(".slot").scrollIntoView({ block: "start" });

  const { result, problem } = await answer;
  setBusy(false, problem ?? "The report is ready.");
  const sheet = problem ? slip(problem) : report(result, about);
  if (result) sheet.append(lastRow(result));
  history.replaceState(null, "", result?.link ? `/?check=${encodeURIComponent(result.link)}` : "/");
  await print(sheet, BLANK_PAPER);
  sheet.focus({ preventScroll: true });
}

function lastRow(result) {
  const again = make("button", { className: "do", type: "button" }, "Check something else");
  again.addEventListener("click", () => {
    input.select();
    input.scrollIntoView({ block: "center" });
  });
  if (!result.link) return make("footer", {}, again);
  const share = make("button", { className: "do", type: "button" }, "Copy a link to this report");
  share.addEventListener("click", async () => {
    await navigator.clipboard.writeText(location.href);
    share.textContent = "Link copied";
  });
  return make("footer", {}, again, share);
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  check();
});

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit();
});

form.addEventListener("click", ({ target }) => {
  if (!target.dataset.example) return;
  input.value = examples[target.dataset.example];
  check();
});

// A shared link opens its report at once. Everyone else sees a sample.
const shared = new URLSearchParams(location.search).get("check") ?? "";
if (PULL_REQUEST.test(shared)) {
  input.value = shared;
  check();
} else {
  const sample = await fetch("/sample.json").then((answer) => answer.json());
  print(report(sample, about, true));
}
