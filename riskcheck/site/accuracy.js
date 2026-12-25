// The slider that shows how many problems you find for the time you have.

import { fill, ticks } from "./dom.js";
import { whenSeen } from "./ink.js";

export function setUpAccuracy(results) {
  const slider = document.querySelector("#share");
  const percent = (value) => Math.round(value * 100);
  const facts = {
    changes: results.changes.toLocaleString("en"),
    projects: results.projects,
    high: percent(results.risk_levels.find(({ level }) => level === "high").needed_fixing),
    inside_model: percent(results.found_by_checking_riskiest_20_percent_inside_each_project.model),
    inside_biggest: percent(results.found_by_checking_riskiest_20_percent_inside_each_project.biggest_changes_first),
  };
  for (const [name, value] of Object.entries(facts)) document.querySelector(`[data-fact=${name}]`).textContent = value;

  const lanes = [...document.querySelectorAll("[data-lane]")].map((lane) => {
    const row = ticks();
    lane.append(row);
    return { row, number: lane.querySelector("b"), curve: results.found_by_share_checked[lane.dataset.lane] };
  });

  function show() {
    const share = Number(slider.value);
    document.querySelector("#share-text").textContent = share;
    slider.style.setProperty("--done", `${((share - 5) / 95) * 100}%`);
    for (const { row, number, curve } of lanes) {
      const found = curve ? percent(curve[share / 5 - 1]) : share; // in random order you find what you check
      number.textContent = found;
      fill(row, found);
    }
  }

  slider.addEventListener("input", show);
  whenSeen(slider, show);
}
