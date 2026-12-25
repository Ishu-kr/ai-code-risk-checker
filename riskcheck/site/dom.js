// Small helpers for building the page.

/** Everything is added as text, never as HTML, because the code comes from strangers. */
export function make(tag, options = {}, ...children) {
  const node = Object.assign(document.createElement(tag), options);
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

export function plural(count, word) {
  return `${count.toLocaleString("en")} ${word}${count === 1 ? "" : "s"}`;
}

/** Shows `names in backticks` as code. */
export function withCode(text) {
  return text.split("`").map((part, index) => (index % 2 ? make("code", {}, part) : part));
}

/** A row of 100 marks. Call `fill` to colour the first ones. */
export function ticks() {
  const marks = Array.from({ length: 100 }, (_, index) => {
    const mark = document.createElement("i");
    mark.style.setProperty("--n", index);
    return mark;
  });
  const row = make("span", { className: "ticks" }, marks);
  row.setAttribute("aria-hidden", "true");
  return row;
}

export function fill(row, count) {
  [...row.children].forEach((mark, index) => mark.classList.toggle("on", index < count));
}
