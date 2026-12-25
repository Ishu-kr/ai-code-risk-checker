// Everything that moves: the paper, the pen and the stamp.
// People who ask for less motion get the finished page at once.

const LINE = 24; // the height of one printed line, as in style.css
const calm = matchMedia("(prefers-reduced-motion: reduce)");
let paperStops = Promise.resolve(); // nothing is drawn on paper that is still moving

// --- Paper -------------------------------------------------------------------------

/** Slides a sheet out of the printer, line by line. `from` is how much paper is already showing. */
export async function feedOut(feed, sheet, from = 0) {
  feed.replaceChildren(sheet);
  if (calm.matches) return;
  const length = Math.min(sheet.offsetHeight, Math.max(innerHeight, 600)); // nobody sees further down than the screen
  const lines = Math.max(1, Math.ceil((length - from) / LINE));
  const timing = { duration: lines * 26, easing: `steps(${lines})` };
  const showing = (height) => `inset(0 -5rem calc(100% - ${height}px) -5rem)`;
  feed.animate({ clipPath: [showing(from), showing(length)] }, timing);
  const { finished } = sheet.animate({ transform: [`translateY(${from - length}px)`, "none"] }, timing);
  paperStops = finished.catch(() => {});
  await finished;
}

/** Pulls the finished sheet off the printer. */
export async function tearOff(feed) {
  const sheet = feed.firstElementChild;
  if (sheet && !calm.matches) {
    const away = { transform: ["none", "translateY(4rem) rotate(1.5deg)"], opacity: [1, 0] };
    await sheet.animate(away, { duration: 200, easing: "ease-in" }).finished;
  }
  feed.replaceChildren();
}

export function stampDown(stamp) {
  if (calm.matches) return;
  const landing = { opacity: [0, 1], scale: [2.4, 1], rotate: ["4deg", "-6deg"] };
  stamp.animate(landing, { duration: 170, easing: "cubic-bezier(0.6, 0, 1, 0.6)" });
  stamp.closest(".sheet").animate({ translate: ["0 0", "0 5px", "0 0"] }, { duration: 150, delay: 170 });
}

// --- Things that wait until you scroll to them ----------------------------------------

const waiting = new Map();
const watcher = new IntersectionObserver(
  (entries) => {
    for (const { isIntersecting, target } of entries) {
      if (!isIntersecting) continue;
      watcher.unobserve(target);
      paperStops.then(waiting.get(target));
      waiting.delete(target);
    }
  },
  { rootMargin: "0px 0px -10% 0px" },
);

/** Runs `action` once, when the element comes into view. */
export function whenSeen(element, action) {
  if (calm.matches) return action();
  waiting.set(element, action);
  watcher.observe(element);
}

// --- Pen ---------------------------------------------------------------------------

let penIsFree = 0; // when the pen is done with the mark before

/** There is one pen, so marks take turns. Returns how long to wait. */
function takeTurn(time) {
  const now = performance.now();
  const start = Math.min(Math.max(now, penIsFree), now + 1200);
  penIsFree = start + time;
  return start - now;
}

/** Draws a pen mark over an element once it is in view, then writes the note that belongs to it.
 *  `shape` turns the element's width and height into a path. */
export function draw(element, shape, note, time = 420) {
  const space = "http://www.w3.org/2000/svg";
  const mark = document.createElementNS(space, "svg");
  const path = document.createElementNS(space, "path");
  mark.setAttribute("class", "pen");
  mark.setAttribute("aria-hidden", "true");
  path.setAttribute("pathLength", 1);
  mark.append(path);
  element.append(mark);
  new ResizeObserver(() => path.setAttribute("d", shape(element.offsetWidth, element.offsetHeight))).observe(element);
  if (!calm.matches) note.classList.add("unwritten");
  whenSeen(element, () => {
    mark.classList.add("drawn");
    note.classList.remove("unwritten");
    if (calm.matches) return;
    const delay = takeTurn(time);
    path.animate({ strokeDashoffset: [1.02, 0] }, { duration: time, delay, fill: "backwards", easing: "cubic-bezier(0.5, 0, 0.3, 1)" });
    const writing = { clipPath: ["inset(-4px 100% -4px 0)", "inset(-4px 0 -4px 0)"] };
    note.animate(writing, { duration: time, delay: delay + time * 0.7, fill: "backwards" });
  });
}

/** Lets a drawing that is already on the page draw its own pen marks and bars when it comes into view. */
export function drawPicture(picture) {
  picture.classList.add("undrawn");
  whenSeen(picture, () => {
    picture.classList.remove("undrawn");
    if (calm.matches) return;
    picture.querySelectorAll(".red").forEach((path, index) => {
      const length = path.getTotalLength() + 2;
      const strokes = { strokeDasharray: [`0 ${length}`, `${length} 0`] };
      path.animate(strokes, { duration: 420, delay: 250 + index * 420, fill: "backwards", easing: "ease-in-out" });
    });
  });
}

/** A loop around some text. A hand never closes it exactly where it began. */
export function circle(width, height) {
  const [across, down] = [width / 2 + 9, height / 2 + 2];
  const points = Array.from({ length: 33 }, (_, step) => {
    const angle = -2.4 + (step / 32) * 2 * Math.PI * 1.07;
    const [x, y] = [Math.cos(angle), Math.sin(angle)];
    const drift = (step / 32) * 4 + Math.sin(step * 0.9 + width) * 0.8;
    return [
      width / 2 + Math.sign(x) * Math.abs(x) ** 0.55 * (across + drift),
      height / 2 + Math.sign(y) * Math.abs(y) ** 0.8 * (down + drift * 0.6),
    ];
  });
  return smooth(points);
}

/** One long stroke through a block of code that is no longer needed. */
export function crossOut(width, height) {
  return smooth([
    [-6, height - 2],
    [width * 0.3, height * 0.7],
    [width * 0.65, height * 0.34],
    [width + 6, 2],
  ]);
}

function smooth(points) {
  const [first, ...rest] = points;
  let path = `M${first}`;
  rest.forEach((point, index) => {
    const next = rest[index + 1];
    path += next ? `Q${point} ${(point[0] + next[0]) / 2},${(point[1] + next[1]) / 2}` : `L${point}`;
  });
  return path;
}
