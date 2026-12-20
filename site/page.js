// The chart, the tabs and the copy buttons. Without JavaScript the rest of the page still works.
"use strict";

// Logistic growth from examples/contracts/logistic.yaml at its nominal rate and initial value.
const RATE = 0.8, START = 0.5, END = 6, SAMPLES = 121;
const LIMIT = { absolute: 1e-6, relative: 1e-6 };
const times = Array.from({ length: SAMPLES }, (_, i) => (END * i) / (SAMPLES - 1));
const growth = (capacity, t) => capacity / (1 + ((capacity - START) / START) * Math.exp(-RATE * t));
const byId = (id) => document.getElementById(id);

function judge(capacity) {
  const exact = times.map((t) => growth(capacity, t));
  const program = times.map((t) => growth(3, t)); // the fault of the example
  const error = Math.max(...exact.map((value, i) => Math.abs(value - program[i])));
  const allowed = LIMIT.absolute + LIMIT.relative * Math.max(...exact);
  return { exact, program, error, allowed, pass: error <= allowed };
}

const SVG = "http://www.w3.org/2000/svg";
const BOX = { left: 50, right: 552, top: 16, bottom: 264 };
const x = (t) => BOX.left + (t / END) * (BOX.right - BOX.left);
const y = (value) => BOX.bottom - (value / 6) * (BOX.bottom - BOX.top);
const plot = byId("plot");

function draw(name, attributes, text) {
  const node = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return plot.appendChild(node);
}

for (const value of [0, 2, 4, 6]) {
  draw("line", { class: value ? "grid" : "axis", x1: BOX.left, x2: BOX.right, y1: y(value), y2: y(value) });
  draw("text", { class: "tick", x: BOX.left - 8, y: y(value) + 4, "text-anchor": "end" }, value === 6 ? "6 kg" : value);
}
for (const t of [0, 2, 4, 6]) {
  draw("text", { class: "tick", x: x(t), y: BOX.bottom + 24, "text-anchor": t === 6 ? "end" : "middle" }, t === 6 ? "6 s" : t);
}
const gap = draw("path", { class: "gap" });
const lines = { program: draw("path", { class: "program" }), exact: draw("path", { class: "exact" }) };
const cross = draw("line", { class: "cross", y1: BOX.top, y2: BOX.bottom, visibility: "hidden" });

const path = (values) => values.map((value, i) => `${i ? "L" : "M"}${x(times[i]).toFixed(1)} ${y(value).toFixed(1)}`).join("");
// Fixed digits for ordinary sizes, so that a number does not jump while the slider moves.
const size = (value) => (value === 0 ? "0" : value < 1e-3 ? value.toFixed(7) : value.toFixed(4)) + " kg";
let shown;

function show(capacity) {
  shown = judge(capacity);
  lines.exact.setAttribute("d", path(shown.exact));
  lines.program.setAttribute("d", path(shown.program));
  const back = shown.program.map((value, i) => `L${x(times[i]).toFixed(1)} ${y(value).toFixed(1)}`).reverse().join("");
  gap.setAttribute("d", path(shown.exact) + back + "Z");
  byId("capacity-text").textContent = `${capacity.toFixed(2)} kg`;
  byId("error").textContent = size(shown.error);
  byId("allowed").textContent = size(shown.allowed);
  const verdict = byId("verdict");
  verdict.textContent = shown.pass ? "holds here" : "fails here";
  verdict.className = `verdict ${shown.pass ? "pass" : "fail"}`;
  const rows = [0, 1, 2, 3, 4, 5, 6].map((t) => {
    const row = document.createElement("tr");
    const i = t * 20;
    for (const text of [t, shown.exact[i].toFixed(4), shown.program[i].toFixed(4)]) {
      row.appendChild(document.createElement("td")).textContent = text;
    }
    return row;
  });
  byId("numbers").tBodies[0].replaceChildren(...rows);
}

const slider = byId("capacity");
let entrance = 0;
slider.addEventListener("input", () => {
  cancelAnimationFrame(entrance);
  show(Number(slider.value));
});

// Once after loading, the capacity moves from the harmless value to one that shows the fault.
const target = Number(slider.value);
if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
  show(target);
} else {
  slider.value = 3;
  show(3);
  let begin;
  const step = (now) => {
    begin ??= now + 700;
    const part = Math.min(Math.max((now - begin) / 1400, 0), 1);
    const value = 3 + (target - 3) * (1 - (1 - part) ** 3);
    slider.value = value;
    show(part < 1 ? value : target);
    if (part < 1) entrance = requestAnimationFrame(step);
  };
  entrance = requestAnimationFrame(step);
}

const tip = byId("tip");
function point(event) {
  const frame = plot.getBoundingClientRect();
  const place = ((event.clientX - frame.left) / frame.width) * 560;
  const i = Math.round(Math.min(Math.max((place - BOX.left) / (BOX.right - BOX.left), 0), 1) * (SAMPLES - 1));
  cross.setAttribute("x1", x(times[i]));
  cross.setAttribute("x2", x(times[i]));
  cross.setAttribute("visibility", "visible");
  tip.replaceChildren();
  const head = tip.appendChild(document.createElement("p"));
  head.textContent = `${times[i].toFixed(2)} s`;
  for (const name of ["exact", "program"]) {
    const row = tip.appendChild(document.createElement("p"));
    row.appendChild(document.createElement("i")).className = `key ${name}`;
    row.appendChild(document.createElement("strong")).textContent = `${shown[name][i].toFixed(4)} kg`;
    row.append(name);
  }
  tip.hidden = false;
  const left = (x(times[i]) / 560) * frame.width;
  tip.style.left = `${left > frame.width / 2 ? left - tip.offsetWidth - 12 : left + 12}px`;
}
plot.addEventListener("pointermove", point);
plot.addEventListener("pointerdown", point);
plot.addEventListener("pointerleave", () => {
  tip.hidden = true;
  cross.setAttribute("visibility", "hidden");
});

const tabs = [...document.querySelectorAll('[role="tab"]')];
function choose(tab) {
  for (const item of tabs) {
    const active = item === tab;
    item.setAttribute("aria-selected", active);
    item.tabIndex = active ? 0 : -1;
    byId(item.getAttribute("aria-controls")).hidden = !active;
  }
}
tabs.forEach((tab, i) => {
  tab.addEventListener("click", () => choose(tab));
  tab.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    const next = tabs[(i + 1) % tabs.length];
    choose(next);
    next.focus();
  });
});

for (const button of document.querySelectorAll(".copy")) {
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(byId(button.dataset.copy).textContent);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Select and copy";
    }
    setTimeout(() => (button.textContent = "Copy"), 2000);
  });
}
