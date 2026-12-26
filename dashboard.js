const $ = selector => document.querySelector(selector);
const el = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const svg = (tag, attributes = {}, text) => {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text != null) node.textContent = text;
  return node;
};
const num = value => value == null || value === "" || !Number.isFinite(Number(value)) ? null : Number(value);
const fmt = value => value == null ? "—" : Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
const pct = value => value == null ? "—" : fmt(value) + "%";
const dateLabel = (date, short = false) => {
  if (!date) return "—";
  const parsed = new Date(date + "T12:00:00");
  return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleDateString(undefined, {
    month: "short", day: "numeric", ...(short ? {} : { year: "numeric" })
  });
};
const post = { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" };
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
let data, periodId, courseId, scenarios = [], draftActive = false, draftAdded = false;
let assignmentEdits = new Map(), openEditors = new Set(), contextKey = null;
let activeArea = "grades", areaRequest = 0, hostedMode = false;
const simulationContexts = new Map();
const selectWidgets = new WeakMap();
let activeSelect = null;
if (typeof document.addEventListener === "function") {
  document.addEventListener("pointerdown", event => {
    if (activeSelect && !activeSelect.shell.contains(event.target)) activeSelect.close();
  });
}

// Move the light across floating controls as the pointer moves.
if (typeof document.addEventListener === "function") {
  const glassSelector = ".topbar, .gpa-card, .overview-panel, .area-nav button, .period-button, .analysis-period, .button, .select-trigger, .grade-link";
  let glassSurface = null, glassFrame = 0, glassPoint = null;
  const clearGlass = () => {
    if (glassSurface) {
      glassSurface.style.removeProperty("--glass-x");
      glassSurface.style.removeProperty("--glass-y");
    }
    glassSurface = null;
  };
  document.addEventListener("pointermove", event => {
    if (event.pointerType !== "mouse" && event.pointerType !== "pen") return;
    const surface = event.target.closest?.(glassSelector) || null;
    if (surface !== glassSurface) { clearGlass(); glassSurface = surface; }
    if (!surface) return;
    glassPoint = { x: event.clientX, y: event.clientY, surface };
    if (!glassFrame) glassFrame = requestAnimationFrame(() => {
      glassFrame = 0;
      if (!glassPoint || glassPoint.surface !== glassSurface) return;
      const bounds = glassSurface.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      glassSurface.style.setProperty("--glass-x", ((glassPoint.x - bounds.left) / bounds.width * 100) + "%");
      glassSurface.style.setProperty("--glass-y", ((glassPoint.y - bounds.top) / bounds.height * 100) + "%");
    });
  }, { passive: true });
  document.addEventListener("pointerout", event => {
    if (glassSurface && !glassSurface.contains(event.relatedTarget)) clearGlass();
  }, { passive: true });
}

function categoryTone(name) {
  const { categories, assignments } = details();
  const names = [...new Set([...categories.map(c => c.name), ...assignments.map(a => a.category)])];
  const index = names.indexOf(name);
  return "tone-" + Math.max(0, index) % 6;
}

function enhanceSelect(select, label, colored = false) {
  let widget = selectWidgets.get(select);
  if (!widget) {
    const shell = el("div", null, "select-widget");
    const trigger = el("button", null, "select-trigger");
    trigger.type = "button";
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-label", label);
    const menu = el("div", null, "select-menu");
    menu.setAttribute("role", "listbox");
    menu.setAttribute("aria-label", label);
    menu.hidden = true;
    shell.append(trigger, menu);
    select.after(shell);
    select.hidden = true;
    const close = () => {
      if (activeSelect === widget) activeSelect = null;
      menu.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
    };
    const open = () => {
      activeSelect?.close();
      activeSelect = widget;
      menu.hidden = false; trigger.setAttribute("aria-expanded", "true");
      (menu.querySelector('[aria-selected="true"]') || menu.querySelector("button"))?.focus();
    };
    trigger.addEventListener("click", () => menu.hidden ? open() : close());
    trigger.addEventListener("keydown", event => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); open(); }
    });
    menu.addEventListener("keydown", event => {
      const options = [...menu.querySelectorAll("button")], index = options.indexOf(document.activeElement);
      if (event.key === "Escape") { event.preventDefault(); close(); trigger.focus(); }
      else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
        event.preventDefault();
        const next = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1
          : (index + (event.key === "ArrowDown" ? 1 : -1) + options.length) % options.length;
        options[next]?.focus();
      }
    });
    shell.addEventListener("focusout", event => { if (!shell.contains(event.relatedTarget)) close(); });
    widget = { shell, trigger, menu, close };
    selectWidgets.set(select, widget);
  }
  const { trigger, menu, close } = widget;
  const optionContent = (text, value) => {
    const fragment = document.createDocumentFragment();
    if (colored && value) fragment.append(el("i", null, "category-dot " + categoryTone(value)));
    fragment.append(el("span", text));
    return fragment;
  };
  const selectedText = select.selectedOptions[0]?.textContent || "Select";
  trigger.setAttribute("aria-label", label + ", " + selectedText);
  trigger.replaceChildren(optionContent(selectedText, select.value));
  trigger.disabled = select.disabled || !select.options.length;
  trigger.append(el("i", null, "select-chevron"));
  menu.replaceChildren();
  for (const option of select.options) {
    const button = el("button", null, "select-option");
    button.type = "button";
    button.setAttribute("role", "option");
    button.tabIndex = -1;
    button.setAttribute("aria-selected", String(option.selected));
    button.append(optionContent(option.textContent, option.value));
    button.addEventListener("click", () => {
      select.value = option.value;
      close();
      select.dispatchEvent(new Event("change", { bubbles: true }));
      trigger.focus();
    });
    menu.append(button);
  }
  return widget.shell;
}

async function request(path, options) {
  const response = await fetch(path, { cache: "no-store", ...options });
  let body;
  try { body = await response.json(); }
  catch { throw new Error("The server could not complete the request. Please try again."); }
  if (!response.ok) {
    if (hostedMode && response.status === 401) location.replace("/login");
    const error = new Error(body.error || "Request failed.");
    error.status = response.status;
    throw error;
  }
  return body;
}

function notice(message, login = false, retry = false) {
  $("#notice").hidden = !message;
  $("#notice-text").textContent = message || "";
  $("#login").hidden = !login;
  $("#retry").hidden = !retry;
}
function period() { return data.periods.find(p => p.index === periodId); }
function courses() { return data.classes.filter(c => c.grades[periodId] != null); }
function course() { return data.classes.find(c => c.id === courseId); }
function details() { return course()?.details[periodId] || { categories: [], assignments: [] }; }
function courseTitle(name) {
  const code = /\(([^()]*)\)\s*$/.exec(name)?.[1] || "";
  let title = name.replace(/\s*\([^()]*\)\s*$/, "").trim();
  title = title.replace(/\s+S[12]$/i, "");
  if (/\s+[AB]\s+[AB]$/i.test(title)) title = title.replace(/\s+[AB]$/i, "");
  if (/[AB]$/i.test(code)) title = title.replace(/\s+[AB]$/i, "");
  title = title.replace(/(\d)[AB]$/i, "$1");
  return title;
}
function courseFamily(name) { return courseTitle(name).toLowerCase(); }
function relatedCourse(current, targetPeriod) {
  if (!current) return null;
  if (current.grades[targetPeriod] != null) return current;
  const matches = data.classes.filter(c => c.grades[targetPeriod] != null &&
    courseFamily(c.name) === courseFamily(current.name));
  return matches.length === 1 ? matches[0] : null;
}
function quarterNumber(p) { return /^quarter\s*(\d+)$/i.exec(p.label)?.[1] || null; }
function semesterNumber(p) { return /^semester\s*(\d+)$/i.exec(p.label)?.[1] || null; }
function semesterOf(p) {
  return Number(semesterNumber(p)) || (quarterNumber(p) ? Math.ceil(Number(quarterNumber(p)) / 2) : 0);
}
function semesterPeriods() {
  const s = semesterOf(period());
  if (!s) return [period()];
  return data.periods.filter(p => semesterOf(p) === s && quarterNumber(p))
    .concat(data.periods.filter(p => Number(semesterNumber(p)) === s));
}

function renderNav() {
  const nav = $("#period-nav");
  nav.replaceChildren();
  const choices = data.periods.filter(p => semesterNumber(p) || !semesterOf(p) ||
    !data.periods.some(other => semesterNumber(other) && semesterOf(other) === semesterOf(p)));
  for (const p of choices) {
    const button = el("button", p.label, "period-button");
    button.type = "button";
    if (p.index === periodId || (semesterNumber(p) && semesterOf(p) === semesterOf(period()))) button.setAttribute("aria-current", "page");
    button.addEventListener("click", () => { periodId = p.index; showArea("grades"); renderPeriod(); });
    nav.append(button);
  }
}

function renderPeriod() {
  const related = relatedCourse(course(), periodId);
  if (related) courseId = related.id;
  renderNav();
  const p = period(), s = semesterOf(p);
  const sem = data.periods.find(item => Number(semesterNumber(item)) === s);
  $("#period-title").textContent = sem?.label || p.label;

  $("#period-dates").textContent = sem?.start && sem?.end ? dateLabel(sem.start) + " – " + dateLabel(sem.end) : "";

  renderAnalysisPeriods();
  const list = courses();
  if (!list.some(c => c.id === courseId)) {
    courseId = (list.find(c => c.grades[periodId]?.grade && c.grades[periodId].grade !== "N/A") || list[0])?.id;
  }
  const select = $("#course-select");
  select.replaceChildren();
  for (const c of list) {
    const option = el("option", c.name);
    option.value = c.id;
    select.append(option);
  }
  select.value = courseId || "";
  select.disabled = !list.length;
  enhanceSelect(select, "Class");
  renderCourse();
}

function renderAnalysisPeriods() {
  const nav = $("#analysis-periods");
  nav.replaceChildren();
  for (const p of semesterPeriods()) {
    const button = el("button", p.label, "analysis-period");
    button.type = "button";
    button.setAttribute("aria-pressed", String(p.index === periodId));
    button.addEventListener("click", () => { periodId = p.index; renderPeriod(); });
    nav.append(button);
  }
}

function activateSimulation() {
  const key = JSON.stringify([courseId, periodId]);
  if (key === contextKey) return;
  if (contextKey) simulationContexts.set(contextKey, { assignmentEdits, scenarios });
  const saved = simulationContexts.get(key);
  assignmentEdits = saved?.assignmentEdits || new Map();
  scenarios = saved?.scenarios || [];
  draftActive = false;
  draftAdded = false;
  openEditors = new Set();
  contextKey = key;
}

function renderOverview() {
  const periods = semesterPeriods();
  const head = $("#overview-head"), body = $("#overview-body");
  head.replaceChildren(); body.replaceChildren();
  const header = el("tr");
  header.append(el("th", "Class"));
  for (const p of periods) {
    const th = el("th", quarterNumber(p) ? "Q" + quarterNumber(p) : semesterNumber(p) ? "S" + semesterNumber(p) : p.label);
    th.title = p.label;
    header.append(th);
  }
  head.append(header);
  const candidates = data.classes.filter(c => periods.some(p => c.grades[p.index] != null));
  const counts = new Map();
  for (const c of candidates) {
    const family = courseFamily(c.name);
    for (const p of periods) {
      if (c.grades[p.index] == null) continue;
      const key = family + "|" + p.index;
      counts.set(key, (counts.get(key) || 0) + 1);
    }
  }
  const groups = new Map();
  for (const c of candidates) {
    const family = courseFamily(c.name);
    const ambiguous = periods.some(p => counts.get(family + "|" + p.index) > 1);
    const key = ambiguous ? c.id : family;
    if (!groups.has(key)) groups.set(key, { name: courseTitle(c.name), entries: new Map() });
    const group = groups.get(key);
    for (const p of periods) if (c.grades[p.index] != null) group.entries.set(p.index, c);
  }
  for (const group of groups.values()) {
    const row = el("tr"), name = el("th", group.name, "overview-name");
    name.scope = "row"; row.append(name);
    for (const p of periods) {
      const cell = el("td"), c = group.entries.get(p.index), grade = c?.grades[p.index];
      const value = grade && String(grade.grade || "").toUpperCase() !== "N/A" ? num(grade.score) : null;
      if (!c) cell.textContent = "—";
      else {
        const button = el("button", value == null && /^[ABCDF][+-]?$/i.test(grade.grade) ? grade.grade : pct(value), "grade-link" + (value == null ? " ungraded" : ""));
        button.type = "button";
        button.setAttribute("aria-label", group.name + ", " + p.label + ", " +
          (value == null ? "No grade" : pct(value)) + ". View analysis");
        if (c.id === courseId && p.index === periodId) button.setAttribute("aria-current", "true");
        button.addEventListener("click", () => {
          courseId = c.id; periodId = p.index; renderPeriod();
          $(".detail-heading").scrollIntoView({ behavior: "smooth", block: "start" });
        });
        cell.append(button);
      }
      row.append(cell);
    }
    body.append(row);
  }
}

function weighted(categories) {
  return categories.some(c => c.weight != null && c.weight > 0);
}
function calculated(categories) {
  if (weighted(categories)) {
    let total = 0, weights = 0;
    for (const c of categories) {
      if (c.weight > 0 && c.possible > 0 && c.earned != null) {
        total += c.weight * c.earned / c.possible;
        weights += c.weight;
      }
    }
    return weights ? 100 * total / weights : null;
  }
  const total = categories.reduce((v, c) => ({
    earned: v.earned + (c.earned || 0), possible: v.possible + (c.possible || 0)
  }), { earned: 0, possible: 0 });
  return total.possible ? 100 * total.earned / total.possible : null;
}
function share(category, categories) {
  if (weighted(categories)) {
    const total = categories.reduce((sum, c) => sum + (c.possible > 0 ? Math.max(0, c.weight || 0) : 0), 0);
    return category.possible > 0 && total ? 100 * (category.weight || 0) / total : 0;
  }
  const total = categories.reduce((sum, c) => sum + (c.possible || 0), 0);
  return total ? 100 * (category.possible || 0) / total : 0;
}

function renderWeights() {
  const grade = course()?.grades[periodId];
  const valid = grade && grade.grade && String(grade.grade).toUpperCase() !== "N/A";
  $("#current-grade").textContent = valid ? grade.grade : "";
  $("#current-score").textContent = valid ? pct(num(grade.score)) : "—";
  const categories = details().categories;
  $("#weight-caption").textContent = weighted(categories)
    ? "Category weights reported by StudentVUE"
    : categories.length ? "Points-based estimate · category weights unavailable" : "No category breakdown available";
  const bar = $("#weight-bar"), list = $("#weight-list");
  bar.replaceChildren();
  list.replaceChildren();
  categories.forEach((c, i) => {
    const tone = "tone-" + i % 6;
    const amount = weighted(categories) ? c.weight : share(c, categories);
    if (amount > 0) {
      const segment = el("div", null, "weight-segment " + tone);
      segment.style.flexGrow = String(amount);
      bar.append(segment);
    }
    const item = el("div", null, "weight-item");
    item.append(el("i", null, "weight-dot " + tone), el("span", c.name, "weight-name"),
      el("span", pct(amount), "weight-value"));
    list.append(item);
  });
  bar.hidden = !bar.children.length;
}

function estimateSeries() {
  const { categories, assignments } = details();
  const running = categories.map(c => ({ ...c, earned: 0, possible: 0 }));
  const byName = new Map(running.map(c => [c.name, c]));
  const today = new Date().toISOString().slice(0, 10);
  const dated = assignments.filter(a => a.date && a.date <= today && a.earned != null && a.possible > 0)
    .sort((a, b) => a.date.localeCompare(b.date));
  const points = [];
  let dayCategories = new Set();
  for (let i = 0; i < dated.length; i++) {
    const a = dated[i], c = byName.get(a.category);
    if (c) { c.earned += a.earned; c.possible += a.possible; }
    dayCategories.add(a.category);
    if (i === dated.length - 1 || dated[i + 1].date !== a.date) {
      const value = calculated(running);
      if (value != null) points.push({ date: a.date, value, categories: [...dayCategories] });
      dayCategories = new Set();
    }
  }
  return points;
}

function renderChart() {
  const container = $("#chart");
  container.replaceChildren();
  container.onfocus = container.onblur = container.onkeydown = null;
  container.tabIndex = -1;
  const estimated = estimateSeries();
  const saved = Object.entries(course()?.history?.[periodId] || {})
    .map(([date, value]) => ({ date, value: num(value) })).filter(p => p.value != null)
    .sort((a, b) => a.date.localeCompare(b.date));
  const all = [...estimated, ...saved];
  if (!all.length) {
    container.append(el("p", "No dated scores yet for this class and period.", "empty"));
    return;
  }
  const width = Math.max(280, Math.round(container.clientWidth || 900));
  const height = width < 600 ? 265 : 360, left = 48, right = 18, top = 20, bottom = 42;
  const values = all.map(p => p.value);
  const low = Math.max(0, Math.floor(Math.min(...values, 80) / 10) * 10);
  const high = Math.max(100, Math.ceil(Math.max(...values) / 10) * 10);
  let first = Math.min(...all.map(p => Date.parse(p.date)));
  let last = Math.max(...all.map(p => Date.parse(p.date)));
  if (first === last) { first -= 86400000; last += 86400000; }
  const x = date => left + (Date.parse(date) - first) / (last - first) * (width - left - right);
  const y = value => top + (high - value) / (high - low || 1) * (height - top - bottom);
  const chart = svg("svg", { viewBox: "0 0 " + width + " " + height, role: "img",
    "aria-label": "Grade history chart. Use left and right arrow keys to inspect dates and percentages." });
  for (let i = 0; i <= 4; i++) {
    const value = low + (high - low) * i / 4, yy = y(value);
    chart.append(svg("line", { x1: left, x2: width - right, y1: yy, y2: yy, class: "chart-grid" }),
      svg("text", { x: left - 8, y: yy + 4, "text-anchor": "end", class: "chart-label" }, fmt(value) + "%"));
  }
  const ticks = width < 520 ? 2 : 3;
  for (let i = 0; i <= ticks; i++) {
    const date = new Date(first + (last - first) * i / ticks).toISOString().slice(0, 10);
    const xx = left + (width - left - right) * i / ticks;
    chart.append(svg("text", { x: xx, y: height - 10, "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle",
      class: "chart-label" }, dateLabel(date, true)));
  }
  if (estimated.length > 1) {
    chart.append(svg("polyline", { points: estimated.map(p => x(p.date) + "," + y(p.value)).join(" "), class: "estimate-line" }));
  }
  if (saved.length > 1) {
    chart.append(svg("polyline", { points: saved.map(p => x(p.date) + "," + y(p.value)).join(" "), class: "saved-line" }));
  }
  for (const [points, className] of [[estimated, "estimate-point"], [saved, "saved-point"]]) {
    for (const p of points) {
      const tone = p.categories?.length === 1 ? " " + categoryTone(p.categories[0]) : "";
      const point = svg("circle", { cx: x(p.date), cy: y(p.value), r: 4, class: className + tone });
      point.append(svg("title", {}, dateLabel(p.date) + ": " + pct(p.value)));
      chart.append(point);
    }
  }
  const guide = svg("line", { y1: top, y2: height - bottom, class: "chart-guide", visibility: "hidden" });
  const marker = svg("circle", { r: 6, class: "chart-marker", visibility: "hidden" });
  chart.append(guide, marker);
  const tip = el("div", null, "chart-tooltip");
  tip.hidden = true;
  const live = el("span", null, "sr-only");
  live.setAttribute("aria-live", "polite");
  const points = [
    ...estimated.map(p => ({ ...p, kind: "Due-date estimate" })),
    ...saved.map(p => ({ ...p, kind: "Saved grade" }))
  ].sort((a, b) => a.date.localeCompare(b.date));
  let active = -1;
  const show = (index, announce = false) => {
    active = index;
    const p = points[index], xx = x(p.date), yy = y(p.value);
    guide.setAttribute("x1", xx); guide.setAttribute("x2", xx);
    guide.setAttribute("visibility", "visible");
    marker.setAttribute("cx", xx); marker.setAttribute("cy", yy); marker.setAttribute("visibility", "visible");
    tip.replaceChildren(el("strong", pct(p.value)), el("span", dateLabel(p.date)), el("small", p.kind));
    if (p.categories?.length) {
      const categories = el("div", null, "tooltip-categories");
      for (const name of p.categories.slice(0, 4)) {
        const item = el("span");
        item.append(el("i", null, "category-dot " + categoryTone(name)), el("span", name));
        categories.append(item);
      }
      if (p.categories.length > 4) categories.append(el("small", "+" + (p.categories.length - 4) + " more"));
      tip.append(categories);
    }
    tip.hidden = false;
    const scale = chart.getBoundingClientRect().width / width;
    const tipWidth = tip.offsetWidth, tipHeight = tip.offsetHeight;
    const px = Math.max(4, Math.min(container.clientWidth - tipWidth - 4, xx * scale - tipWidth / 2));
    const py = Math.max(2, yy * scale - tipHeight - 12);
    tip.style.left = px + "px"; tip.style.top = py + "px";
    if (announce) live.textContent = pct(p.value) + ", " + dateLabel(p.date) + ", " + p.kind;
  };
  const hide = () => {
    tip.hidden = true; guide.setAttribute("visibility", "hidden"); marker.setAttribute("visibility", "hidden");
    active = -1;
  };
  chart.addEventListener("pointermove", event => {
    const rect = chart.getBoundingClientRect();
    const mx = (event.clientX - rect.left) / rect.width * width;
    const my = (event.clientY - rect.top) / rect.height * height;
    let nearest = 0, distance = Infinity;
    points.forEach((p, i) => {
      const d = Math.abs(x(p.date) - mx) + Math.abs(y(p.value) - my) * .12;
      if (d < distance) { distance = d; nearest = i; }
    });
    show(nearest);
  });
  chart.addEventListener("pointerleave", hide);
  container.tabIndex = 0;
  container.setAttribute("role", "group");
  container.setAttribute("aria-label", "Grade history. Use arrow keys to inspect data points.");
  container.onfocus = () => { if (points.length) show(0, true); };
  container.onblur = hide;
  container.onkeydown = event => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End", "Escape"].includes(event.key)) return;
    event.preventDefault();
    if (event.key === "Escape") { hide(); return; }
    const next = event.key === "Home" ? 0 : event.key === "End" ? points.length - 1
      : Math.max(0, Math.min(points.length - 1, active + (event.key === "ArrowRight" ? 1 : -1)));
    show(next, true);
  };
  container.append(chart, tip, live);
}

function projectGrade(includeNewDraft = true, override = null) {
  const categories = details().categories;
  const updated = categories.map(c => ({ ...c, earned: c.earned || 0, possible: c.possible || 0 }));
  const edits = new Map(assignmentEdits);
  if (override) edits.set(override.assignment.index, override);
  const isWeighted = weighted(categories);
  for (const edit of edits.values()) {
    const a = edit.assignment;
    let c = updated.find(item => item.name === a.category);
    if (!c) {
      if (isWeighted && edit.weight == null) return { error: "Enter the category weight to estimate this score." };
      c = { name: a.category, weight: edit.weight ?? null, earned: 0, possible: 0 };
      updated.push(c);
    } else if (isWeighted && c.weight == null) {
      if (edit.weight == null) return { error: "Enter the category weight to estimate this score." };
      c.weight = edit.weight;
    }
    if (a.earned != null && a.possible > 0) {
      if (c.possible + 0.0001 < a.possible) return { error: "StudentVUE did not provide enough category points for this replacement." };
      c.earned -= a.earned;
      c.possible -= a.possible;
    }
    c.earned += edit.earned;
    c.possible += edit.possible;
  }
  const draft = readDraft();
  const additions = includeNewDraft && draftActive && draft ? [...scenarios, draft] : scenarios;
  for (const s of additions) {
    const c = updated.find(item => item.name === s.category);
    if (c) { c.earned += s.earned; c.possible += s.possible; }
  }
  const baseline = calculated(categories), projected = calculated(updated);
  const grade = course()?.grades[periodId];
  const actual = grade?.grade && String(grade.grade).toUpperCase() !== "N/A" ? num(grade.score) : null;
  const value = projected == null ? null : actual != null && baseline != null ? actual + projected - baseline : projected;
  return { value, actual };
}

function renderScenario() {
  const categories = details().categories;
  const draft = readDraft();
  const addButton = $('#whatif-form button[type="submit"]');
  addButton.disabled = !draft || draftAdded;
  addButton.textContent = draftAdded ? "Scenario added" : "Add to scenarios";
  const preview = assignmentEdits.size || scenarios.length || (draftActive && draft);
  const { value: estimate, actual, error } = projectGrade();
  $("#projected").textContent = preview && estimate != null ? pct(Math.round(estimate * 100) / 100) : "—";
  const change = $("#projection-change");
  const delta = estimate != null && actual != null && preview ? Math.round((estimate - actual) * 100) / 100 : null;
  change.textContent = error || (delta == null ? "Edit points to preview your grade."
    : (delta > 0 ? "+" : "") + fmt(delta) + " percentage points from " + pct(actual));
  change.className = "muted projection-change" + (delta == null ? "" : delta < 0 ? " negative" : " positive");
  $("#projection-note").textContent = weighted(categories)
    ? "Estimate uses category weights and points within each category."
    : "Estimate uses total points. Teacher rules may differ.";
  const list = $("#scenarios");
  list.replaceChildren();
  for (const [id, edit] of assignmentEdits) {
    const row = el("div", null, "scenario-row");
    row.append(el("i", null, "category-dot " + categoryTone(edit.assignment.category)),
      el("span", edit.assignment.name + " · " + fmt(edit.earned) + "/" + fmt(edit.possible)));
    const remove = el("button", "Remove", "remove-scenario");
    remove.type = "button";
    remove.addEventListener("click", () => {
      assignmentEdits.delete(id);
      openEditors.delete(id);
      renderScenario(); renderAssignments();
    });
    row.append(remove); list.append(row);
  }
  scenarios.forEach((s, i) => {
    const row = el("div", null, "scenario-row");
    row.append(el("i", null, "category-dot " + categoryTone(s.category)),
      el("span", s.category + " · " + fmt(s.earned) + "/" + fmt(s.possible)));
    const remove = el("button", "Remove", "remove-scenario");
    remove.type = "button";
    remove.addEventListener("click", () => { scenarios.splice(i, 1); renderScenario(); });
    row.append(remove);
    list.append(row);
  });
  $("#clear-whatifs").hidden = !assignmentEdits.size && !scenarios.length;
  for (const output of document.querySelectorAll(".edit-projection")) {
    output.textContent = error || (estimate == null ? "Projection unavailable." : "Combined grade · " + pct(Math.round(estimate * 100) / 100));
  }
  renderTarget();
}

function renderTarget() {
  const output = $("#target-result"), select = $("#target-assignment");
  const target = num($("#target-grade").value);
  const index = select.value === "" ? null : Number(select.value);
  const a = index == null ? null : details().assignments[index];
  if (!a || !(a.possible > 0) || target == null || target < 0 || target > 200) {
    output.textContent = "Select an assignment and enter a target grade.";
    return;
  }
  const assignment = { ...a, index };
  const common = { assignment, possible: a.possible, weight: assignmentEdits.get(index)?.weight ?? null };
  const low = projectGrade(false, { ...common, earned: 0 });
  const high = projectGrade(false, { ...common, earned: a.possible });
  if (low.error || high.error || low.value == null || high.value == null || high.value === low.value) {
    output.textContent = low.error || high.error || "A target cannot be estimated for this assignment.";
    return;
  }
  const required = (target - low.value) * a.possible / (high.value - low.value);
  const points = Math.max(0, required);
  output.textContent = "Required score · " + fmt(points) + "/" + fmt(a.possible) + " (" + pct(100 * points / a.possible) + ")" +
    (required > a.possible ? " · Above the available points" : required <= 0 ? " · Already within reach" : "");
}

function readDraft() {
  const earned = num($("#scenario-earned").value), possible = num($("#scenario-possible").value);
  const category = $("#scenario-category").value;
  return earned != null && possible != null && earned >= 0 && possible > 0 && category
    ? { category, earned, possible } : null;
}

function updateRange() {
  const earned = num($("#scenario-earned").value), possible = num($("#scenario-possible").value);
  const score = earned != null && possible > 0 ? Math.round(100 * earned / possible) : null;
  $("#scenario-range").value = String(Math.max(0, Math.min(100, score ?? 0)));
  $("#range-score").textContent = pct(score);
}

function assignmentEditor(a) {
  const row = el("tr", null, "edit-row"), cell = el("td");
  cell.colSpan = 6;
  const editor = el("div", null, "assignment-editor");
  editor.append(el("strong", "What if: " + a.name));
  const previous = assignmentEdits.get(a.index);
  const categories = details().categories;
  const category = categories.find(c => c.name === a.category);
  const needsWeight = weighted(categories) && category?.weight == null;
  const possible = previous?.possible ?? a.possible;
  const sliderLabel = el("label", null, "range-label score-slider");
  const caption = el("span", "Hypothetical score");
  const value = el("output");
  caption.append(value);
  const slider = el("input");
  slider.type = "range"; slider.min = "0"; slider.step = "1";
  slider.dataset.scoreIndex = String(a.index);
  const initial = possible > 0 ? 100 * (previous?.earned ?? a.earned ?? 0) / possible : 0;
  slider.max = String(Math.max(100, Math.ceil(initial / 5) * 5));
  slider.value = String(Math.round(initial));
  slider.disabled = !(possible > 0) || (needsWeight && previous?.weight == null);
  sliderLabel.append(caption, slider);
  editor.append(sliderLabel);
  const settings = el("details", null, "score-settings");
  settings.append(el("summary", "Score settings"));
  const fields = el("div", null, "edit-fields");
  const field = (label, current, min, max) => {
    const wrap = el("label", null, "field"), input = el("input");
    input.type = "number"; input.min = String(min); input.step = "any";
    if (max != null) input.max = String(max);
    input.value = current == null ? "" : String(current);
    wrap.append(el("span", label), input); fields.append(wrap);
    return input;
  };
  const possibleInput = field("Points possible", possible, 0.01);
  const weight = needsWeight ? field("Category weight (%)", previous?.weight, 0, 100) : null;
  settings.append(fields);
  if (!(possible > 0) || (needsWeight && previous?.weight == null)) settings.open = true;
  editor.append(settings);
  const output = el("p", null, "edit-projection");
  output.setAttribute("aria-live", "polite");
  const actions = el("div", null, "edit-actions");
  const done = el("button", "Done", "button primary");
  done.type = "button";
  done.addEventListener("click", () => {
    openEditors.delete(a.index);
    renderAssignments(); renderScenario();
    document.querySelector('[data-edit-index="' + a.index + '"]')?.focus();
  });
  const reset = el("button", "Reset score", "button secondary");
  reset.type = "button";
  reset.disabled = !previous;
  reset.addEventListener("click", () => {
    assignmentEdits.delete(a.index);
    renderAssignments(); renderScenario();
  });
  actions.append(done, reset);
  editor.append(output, actions);
  const showScore = () => {
    const p = num(possibleInput.value), percent = Number(slider.value);
    const earned = p > 0 ? Math.round(p * percent) / 100 : null;
    value.textContent = earned == null ? "Set points possible" : pct(percent) + " · " + fmt(earned) + "/" + fmt(p);
    slider.setAttribute("aria-valuetext", value.textContent);
    return { p, earned, w: weight ? num(weight.value) : null };
  };
  const update = () => {
    const { p, earned, w } = showScore();
    const valid = p > 0 && (!weight || (w != null && w >= 0 && w <= 100));
    slider.disabled = !valid;
    if (valid) assignmentEdits.set(a.index, { assignment: a, earned, possible: p, weight: w });
    else assignmentEdits.delete(a.index);
    reset.disabled = !valid;
    const badge = document.querySelector('[data-score-preview="' + a.index + '"]');
    if (badge) {
      badge.hidden = !valid;
      badge.textContent = valid ? "What-if " + fmt(earned) + "/" + fmt(p) : "";
    }
    renderScenario();
  };
  slider.addEventListener("input", update);
  possibleInput.addEventListener("input", update);
  weight?.addEventListener("input", update);
  showScore();
  const result = projectGrade();
  output.textContent = result.error || (result.value == null ? "Projection unavailable." : "Combined grade · " + pct(Math.round(result.value * 100) / 100));
  cell.append(editor); row.append(cell);
  return row;
}

function renderAssignments() {
  const all = details().assignments.map((a, index) => ({ ...a, index }));
  const search = $("#search").value.trim().toLowerCase();
  const filter = $("#category-filter").value;
  const rows = all.filter(a => (!filter || a.category === filter) &&
    (!search || (a.name + " " + a.category).toLowerCase().includes(search)))
    .sort((a, b) => (b.date || "").localeCompare(a.date || ""));
  $("#assignment-count").textContent = rows.length + " of " + all.length + " assignments";
  const body = $("#assignment-rows");
  body.replaceChildren();
  const categories = details().categories;
  for (const a of rows) {
    const row = el("tr");
    const categoryCell = el("td", null, "category-cell");
    const badge = el("span", null, "category-badge " + categoryTone(a.category));
    badge.append(el("i", null, "category-dot " + categoryTone(a.category)), el("span", a.category));
    categoryCell.append(badge);
    const scoreCell = el("td", a.display, "score-cell");
    const preview = assignmentEdits.get(a.index);
    const badgeScore = el("span", preview ? "What-if " + fmt(preview.earned) + "/" + fmt(preview.possible) : "", "score-preview");
    badgeScore.dataset.scorePreview = String(a.index); badgeScore.hidden = !preview;
    scoreCell.append(badgeScore);
    row.append(el("td", a.name, "assignment-name"), categoryCell,
      el("td", dateLabel(a.date), "date-cell"), scoreCell);
    const category = categories.find(c => c.name === a.category);
    const weight = category && category.possible > 0 && a.possible > 0
      ? share(category, categories) * a.possible / category.possible : null;
    row.append(el("td", weight == null ? "—" : pct(Math.round(weight * 100) / 100), "score-cell"));
    const action = el("td");
    const isOpen = openEditors.has(a.index);
    const button = el("button", isOpen ? "Close slider" : preview ? "Edit what-if" : "Try score", "remove-scenario");
    button.type = "button";
    button.dataset.editIndex = String(a.index);
    button.setAttribute("aria-label", "Try a score for " + a.name);
    button.setAttribute("aria-expanded", String(isOpen));
    button.addEventListener("click", () => {
      if (openEditors.has(a.index)) openEditors.delete(a.index);
      else openEditors.add(a.index);
      renderAssignments(); renderScenario();
      if (openEditors.has(a.index)) {
        const slider = document.querySelector('[data-score-index="' + a.index + '"]');
        if (slider && !slider.disabled) slider.focus();
        else slider?.closest(".assignment-editor")?.querySelector("input[type=number]")?.focus();
      } else document.querySelector('[data-edit-index="' + a.index + '"]')?.focus();
    });
    action.append(button); row.append(action);
    body.append(row);
    if (isOpen) body.append(assignmentEditor(a));
  }
  if (!rows.length) {
    const row = el("tr"), cell = el("td", "No assignments match this view.", "empty");
    cell.colSpan = 6;
    row.append(cell); body.append(row);
  }
}

function renderCourse() {
  activateSimulation();
  renderOverview();
  renderWeights();
  renderChart();
  const categories = details().categories;
  const select = $("#scenario-category"), filter = $("#category-filter");
  select.replaceChildren();
  filter.replaceChildren(new Option("All categories", ""));
  for (const c of categories) {
    select.append(new Option(c.name, c.name));
    filter.append(new Option(c.name, c.name));
  }
  $('#whatif-form button[type="submit"]').disabled = !categories.length;
  select.disabled = !categories.length;
  enhanceSelect($("#course-select"), "Class");
  enhanceSelect(select, "Assignment category", true);
  enhanceSelect(filter, "Filter by category", true);
  const target = $("#target-assignment");
  target.replaceChildren(new Option("Select an assignment", ""));
  details().assignments.forEach((a, index) => {
    if (a.possible > 0) target.append(new Option(a.name, String(index)));
  });
  enhanceSelect(target, "Target assignment");
  $("#search").value = "";
  updateRange();
  renderScenario();
  renderAssignments();
}

$("#target-grade").addEventListener("input", renderTarget);
$("#target-assignment").addEventListener("change", () => {
  enhanceSelect($("#target-assignment"), "Target assignment");
  renderTarget();
});

async function hostedDashboard() {
  const { periods } = await request("/dashboard-periods");
  const results = new Array(periods.length);
  let next = 0;
  async function worker() {
    while (next < periods.length) {
      const index = next++;
      results[index] = await request("/dashboard-data?period=" + encodeURIComponent(periods[index]));
    }
  }
  await Promise.all(Array.from({ length: Math.min(3, periods.length) }, worker));
  const merged = { periods: [], classes: [] }, classes = new Map();
  for (const result of results) {
    for (const period of result.periods) {
      if (!merged.periods.some(p => p.index === period.index)) merged.periods.push(period);
    }
    for (const course of result.classes) {
      if (!classes.has(course.id)) {
        const entry = { ...course, grades: {}, details: {}, history: {} };
        classes.set(course.id, entry);
        merged.classes.push(entry);
      }
      const entry = classes.get(course.id);
      Object.assign(entry.grades, course.grades);
      Object.assign(entry.details, course.details);
      Object.assign(entry.history, course.history);
    }
  }
  return merged;
}

async function loadDashboard(refresh = false) {
  notice("Loading gradebooks… This can take a moment.");
  $("#refresh").disabled = true;
  try {
    if (hostedMode) {
      data = await hostedDashboard();
    } else {
      if (refresh) await request("/dashboard-refresh", post);
      let result = await request("/dashboard-status");
      if (result.state === "idle") {
        await request("/dashboard-refresh", post);
        result = { state: "loading" };
      }
      while (result.state === "loading") {
        await pause(1200);
        result = await request("/dashboard-status");
      }
      if (result.state !== "ready") throw new Error(result.error || "Could not load gradebooks.");
      data = result.data;
    }
    simulationContexts.clear();
    contextKey = null;
    assignmentEdits = new Map(); scenarios = []; openEditors = new Set();
    draftActive = false; draftAdded = false;
    if (!data.periods.length) throw new Error("StudentVUE returned no reporting periods.");
    if (!data.periods.some(p => p.index === periodId)) {
      const today = new Date().toISOString().slice(0, 10);
      const quarters = data.periods.filter(p => quarterNumber(p) && p.start && p.start <= today)
        .sort((a, b) => b.start.localeCompare(a.start));
      periodId = (quarters[0] || data.periods[0]).index;
    }
    $("#dashboard").hidden = activeArea !== "grades";
    $("#refresh").hidden = usesCourseHistory(activeArea);
    $("#connection").textContent = "StudentVUE connected";
    $("#connection").classList.add("online");
    notice("");
    renderPeriod();
  } catch (error) {
    notice(error.status === 401 ? "Log in to load your grades." : error.message === "Failed to fetch"
      ? "The local server could not be reached." : error.message, error.status === 401, error.status !== 401);
  } finally { $("#refresh").disabled = false; }
}

$("#course-select").addEventListener("change", event => { courseId = event.target.value; renderCourse(); });
function closeFilteredEditor() {
  openEditors.clear();
}
$("#clear-whatifs").addEventListener("click", () => {
  assignmentEdits.clear(); scenarios = []; openEditors.clear();
  draftActive = false; draftAdded = false;
  renderAssignments(); renderScenario();
});
$("#search").addEventListener("input", () => { closeFilteredEditor(); renderAssignments(); });
$("#category-filter").addEventListener("change", () => {
  closeFilteredEditor();
  enhanceSelect($("#category-filter"), "Filter by category", true);
  renderAssignments();
});
$("#scenario-category").addEventListener("change", () => {
  enhanceSelect($("#scenario-category"), "Assignment category", true);
  draftActive = true; draftAdded = false; renderScenario();
});
for (const input of [$("#scenario-earned"), $("#scenario-possible")]) {
  input.addEventListener("input", () => { draftActive = true; draftAdded = false; updateRange(); renderScenario(); });
}
$("#scenario-range").addEventListener("input", event => {
  const possible = num($("#scenario-possible").value);
  if (possible > 0) $("#scenario-earned").value = String(Math.round(possible * Number(event.target.value)) / 100);
  draftActive = true; draftAdded = false; updateRange(); renderScenario();
});
$("#whatif-form").addEventListener("submit", event => {
  event.preventDefault();
  const draft = readDraft();
  if (!draft || draftAdded) return;
  scenarios.push(draft);
  draftActive = false; draftAdded = true;
  renderScenario();
});
const areaInfo = {
  gpa: ["GPA", "Reported by StudentVUE at your last sign-in."],
  history: ["Course history", "StudentVUE records from your last sign-in."],
  schedule: ["Schedule", "Classes and rooms by term."],
  attendance: ["Attendance", "Attendance events and totals by period."],
  documents: ["Documents", "Report cards, transcripts, and other school documents."],
  mail: ["Mail", "School messages available through StudentVUE."],
  student: ["Student info", "Your school and counselor information."]
};

const usesCourseHistory = area => area === "gpa" || area === "history";

function showArea(area) {
  if (area !== "grades" && !areaInfo[area]) return;
  activeArea = area;
  $("#refresh").hidden = usesCourseHistory(area) || !data;
  areaRequest++;
  $("#dashboard").hidden = area !== "grades" || !data;
  $("#area-view").hidden = area === "grades";
  if (area !== "grades") notice("");
  else if (!data) notice("Loading gradebooks… This can take a moment.");
  for (const button of document.querySelectorAll("[data-area]")) {
    if (button.dataset.area === area) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  if (area !== "grades") {
    $("#area-title").textContent = areaInfo[area][0];
    $("#area-description").textContent = areaInfo[area][1];
    loadArea(area);
  }
}

function areaTable(headers, rows) {
  const wrap = el("div", null, "table-wrap"), table = el("table");
  const head = el("thead"), header = el("tr"), body = el("tbody");
  headers.forEach(h => header.append(el("th", h)));
  head.append(header);
  rows.forEach(values => {
    const row = el("tr");
    values.forEach(value => row.append(el("td", value == null || value === "" ? "—" : String(value))));
    body.append(row);
  });
  table.append(head, body); wrap.append(table);
  return wrap;
}

function gradeLabel(value) {
  const grade = String(value ?? "").trim();
  if (/^(K|KG|0|00)$/i.test(grade)) return "Kindergarten";
  if (/^(PK|Pre-K)$/i.test(grade)) return "Pre-K";
  if (!/^\d{1,2}$/.test(grade)) return grade || "Grade unavailable";
  const n = Number(grade);
  const suffix = n >= 11 && n <= 13 ? "th" : ({1:"st", 2:"nd", 3:"rd"}[n % 10] || "th");
  return n + suffix + " grade";
}

function renderGpa(root, record) {
  const summary = el("div", null, "gpa-summary");
  for (const g of record.gpas || []) {
    const card = el("div", null, "gpa-card");
    card.append(el("span", g.label), el("strong", g.score));
    if (g.date) card.append(el("small", "Reported " + g.date));
    summary.append(card);
  }
  if (summary.children.length) root.append(summary);
  else root.append(el("p", "GPA unavailable. Sign out and back in to check StudentVUE again.", "muted"));

  const heading = el("div", null, "gpa-heading");
  const history = el("button", "Course history →", "button secondary");
  history.type = "button";
  history.addEventListener("click", () => {
    showArea("history");
    $("#area-title").setAttribute("tabindex", "-1");
    $("#area-title").focus();
  });
  heading.append(el("h2", "Course weighting"), history);
  root.append(heading);
  renderHistory(root, record, true);
}

function renderHistory(root, record, gpaView = false) {
  const terms = [...(record.terms || [])].sort((a, b) =>
    (Number(b.grade) || 0) - (Number(a.grade) || 0) ||
    b.year.localeCompare(a.year, undefined, { numeric: true }) || Number(b.order) - Number(a.order));
  if (!terms.length && !record.calculations?.length) {
    root.append(el("p", "No course records were available at sign-in. Sign out and back in to load them.", "muted"));
    return;
  }
  const calculations = record.calculations || [];
  const weighted = calculations.find(group => /\bweighted\b/i.test(group.label));
  const programs = { AP: "AP", PS: "Post-secondary", IB: "IB" };
  const program = c => record.transcriptMatched && programs[c.weightCode];
  const allCourses = terms.flatMap(t => t.courses);
  const weightedCourses = allCourses.filter(program);
  const weightedCredits = weightedCourses.reduce((sum, c) => sum + num(c.earned), 0);
  const completedCredits = allCourses.reduce((sum, c) =>
    c.level === "High School" && c.mark && num(c.earned) > 0 ? sum + num(c.earned) : sum, 0);
  if (gpaView && !weightedCourses.length && !calculations.length) {
    root.append(el("p", record.transcriptMatched ? "No completed courses had extra weight." :
      "StudentVUE didn’t provide enough information to verify course weighting.", "history-note"));
    return;
  }
  const views = el("div", null, "history-tabs");
  views.setAttribute("role", "group");
  views.setAttribute("aria-label", "Course lists");
  const tools = el("div", null, "history-filters");
  const search = el("input");
  search.type = "search";
  search.placeholder = "Search classes or codes";
  search.setAttribute("aria-label", search.placeholder);
  const grade = el("select");
  grade.setAttribute("aria-label", "Grade level");
  grade.append(new Option("All grades", ""));
  const gradeTerms = gpaView ? terms.filter(t => t.courses.some(program)) : terms;
  for (const label of new Set(gradeTerms.map(t => gradeLabel(t.grade)))) grade.append(new Option(label, label));
  const counter = el("span", "", "muted");
  counter.setAttribute("role", "status");
  tools.append(search, grade, counter);
  const gradeMenu = enhanceSelect(grade, "Grade level");
  const note = el("p", null, "history-note");
  const list = el("div", null, "history-list");
  root.append(views, note, tools, list);
  let selected = gpaView ? (weighted || (weightedCourses.length ? "weighted" : calculations[0])) : "all";
  const buttons = new Map();
  function addView(label, value) {
    const button = el("button", label, "analysis-period");
    button.type = "button";
    button.addEventListener("click", () => {
      if (value !== selected) search.value = "";
      selected = value;
      update();
    });
    views.append(button);
    buttons.set(value, button);
  }
  if (!gpaView) addView("All courses · " + allCourses.length, "all");
  if (weightedCourses.length) addView("Weighted courses · " + weightedCourses.length, "weighted");
  for (const group of calculations) addView(group.label, group);
  views.hidden = buttons.size < 2;
  function update() {
    for (const [key, button] of buttons) button.setAttribute("aria-pressed", String(key === selected));
    const query = search.value.trim().toLowerCase();
    const matches = (...fields) => fields.join(" ").toLowerCase().includes(query);
    list.replaceChildren();
    note.hidden = false;
    gradeMenu.hidden = typeof selected === "object";
    if (typeof selected === "object") {
      const rows = selected.rows.filter(c => matches(c.title, c.term));
      note.textContent = "StudentVUE includes these courses in " + selected.label +
        ". Credit weight and GPA bonus are separate fields. A dash means the field was blank.";
      counter.textContent = rows.length + " records";
      if (rows.length) list.append(areaTable(
        ["Course", "Term", "Mark", "Mark points", "Credit weight", "Quality points", "GPA bonus"],
        rows.map(c => [c.title, c.term, c.mark, c.markPoints, c.creditWeight, c.points, c.bonus])));
    } else {
      if (record.transcriptMatched && weightedCourses.length) {
        note.textContent = fmt(weightedCredits) + " of " + fmt(completedCredits) +
          " completed credits carry extra weight. Adding one grade point per credit for the programs marked on your transcript matches both StudentVUE GPAs.";
      } else if (record.transcriptMatched) {
        note.textContent = "No completed courses with extra weight appeared on your transcript.";
      } else if (!weighted) {
        note.textContent = "Course weighting couldn’t be verified from StudentVUE. Your reported GPAs are unchanged.";
      } else {
        note.textContent = "Choose “" + weighted.label + "” to see the courses StudentVUE counted.";
      }
      let shown = 0;
      for (const term of terms) {
        const level = gradeLabel(term.grade);
        if (grade.value && grade.value !== level) continue;
        const courses = term.courses.filter(c => matches(c.title, c.id, term.school) &&
          (selected !== "weighted" || program(c)));
        if (!courses.length) continue;
        shown += courses.length;
        const section = el("section", null, "history-term");
        const heading = el("div", null, "history-heading");
        const period = { YR: "Full year", SS: "Summer", S1: "Semester 1", S2: "Semester 2",
          Q1: "Quarter 1", Q2: "Quarter 2", Q3: "Quarter 3", Q4: "Quarter 4" }[term.name] || term.name;
        heading.append(el("h2", [level, period].filter(Boolean).join(" · ")), el("span", term.school));
        const table = el("table"), body = el("tbody"), head = el("thead"), header = el("tr");
        for (const name of ["Course", "Mark", "Attempted", "Earned"]) header.append(el("th", name));
        head.append(header);
        for (const c of courses) {
          const tr = el("tr"), title = el("th", c.title);
          title.scope = "row";
          if (program(c)) title.append(el("span", program(c) + " · Weighted", "bonus-flag"));
          title.append(el("small", [c.id, c.level].filter(Boolean).join(" · ")));
          tr.append(title, el("td", c.mark || "—"), el("td", c.attempted || "—"), el("td", c.earned || "—"));
          body.append(tr);
        }
        table.append(head, body);
        section.append(heading, table);
        list.append(section);
      }
      counter.textContent = shown + (shown === 1 ? " course entry" : " course entries");
    }
    if (!list.children.length) {
      const clear = el("button", "Clear filters", "button secondary");
      clear.type = "button";
      clear.addEventListener("click", () => {
        grade.value = "";
        search.value = "";
        enhanceSelect(grade, "Grade level");
        update();
        search.focus();
      });
      const empty = el("div", null, "history-empty");
      empty.append(el("p", "No matching courses.", "muted"), clear);
      list.append(empty);
    }
  }
  search.addEventListener("input", update);
  grade.addEventListener("change", () => {
    enhanceSelect(grade, "Grade level");
    update();
  });
  update();
}

function renderArea(area, result) {
  const root = $("#area-content");
  root.replaceChildren();
  const empty = text => root.append(el("p", text, "muted"));
  if (area === "gpa") return renderGpa(root, result);
  if (area === "history") return renderHistory(root, result);
  if (area === "attendance") {
    const totals = el("div", null, "area-stats");
    for (const [name, count] of Object.entries(result.totals || {})) {
      const stat = el("div", null, "area-stat");
      stat.append(el("span", name, "muted"), el("strong", count)); totals.append(stat);
    }
    root.append(totals, el("h2", "Attendance events", "area-subheading"));
    if (!result.entries?.length) return empty("No attendance events were returned.");
    for (const event of result.entries) {
      const item = el("details", null, "area-item");
      item.append(el("summary", [event.date, event.reason].filter(Boolean).join(" · ") || "Attendance event"));
      if (event.note) item.append(el("p", event.note, "muted"));
      if (event.periods?.length) item.append(areaTable(["Period", "Class", "Reason"],
        event.periods.map(p => [p.period, p.course, p.reason])));
      root.append(item);
    }
  } else if (area === "schedule") {
    if (!result.terms?.length) return empty("No schedule was returned.");
    for (const term of result.terms) {
      const item = el("details", null, "area-item");
      item.open = root.children.length === 0;
      item.append(el("summary", term.name || "Term"));
      if (term.start || term.end) item.append(el("p", [term.start, term.end].filter(Boolean).join(" – "), "muted"));
      item.append(areaTable(["Period", "Class", "Teacher", "Room"],
        (term.classes || []).map(c => [c.period, c.name, c.teacher, c.room])));
      root.append(item);
    }
  } else if (area === "documents") {
    if (!result.documents?.length) return empty("No documents were returned.");
    const types = [...new Set(result.documents.map(d => d.type).filter(Boolean))].sort();
    const filter = el("select");
    filter.setAttribute("aria-label", "Filter document type");
    filter.append(new Option("All document types", ""));
    types.forEach(t => filter.append(new Option(t, t)));
    const list = el("div", null, "area-list");
    const update = () => {
      list.replaceChildren();
      result.documents.filter(d => !filter.value || d.type === filter.value).forEach(d => {
        const row = el("div", null, "area-item document-row"), info = el("div");
        info.append(el("strong", d.name || d.type || "Document"), el("p", [d.type, d.date].filter(Boolean).join(" · "), "muted"));
        row.append(info);
        if (d.id && /^[A-Za-z0-9-]{1,80}$/.test(d.id)) {
          const link = el("a", "Download PDF", "button secondary");
          link.href = "/document?id=" + encodeURIComponent(d.id); row.append(link);
        }
        list.append(row);
      });
    };
    filter.addEventListener("change", update); root.append(filter, list); update();
  } else if (area === "mail") {
    if (!result.messages?.length) return empty("No school messages were returned.");
    for (const message of result.messages) {
      const item = el("details", null, "area-item");
      item.append(el("summary", message.subject || "School message"));
      item.append(el("p", [message.sender, message.date].filter(Boolean).join(" · "), "muted"));
      item.append(el("p", message.content || "The portal did not include the message body in this listing.", "message-body"));
      root.append(item);
    }
  } else if (area === "student") {
    const fields = Object.entries(result.fields || {});
    if (!fields.length) return empty("No student information was returned.");
    root.append(areaTable(["Field", "Value"], fields));
  }
}

async function loadArea(area) {
  const id = ++areaRequest, root = $("#area-content");
  root.replaceChildren(el("p", "Loading from StudentVUE…", "muted"));
  $("#area-refresh").disabled = true;
  try {
    const result = await request(usesCourseHistory(area) ? "/course-history" : "/area?name=" + encodeURIComponent(area));
    if (id === areaRequest) renderArea(area, result);
  } catch (error) {
    if (id === areaRequest) {
      root.replaceChildren(el("p", error.message, "muted"));
      if (error.status === 401) notice("Log in to load student tools.", true);
    }
  } finally {
    if (id === areaRequest) $("#area-refresh").disabled = false;
  }
}

$("#area-nav").addEventListener("click", event => {
  const button = event.target.closest("[data-area]");
  if (button) { $("#tools").open = false; showArea(button.dataset.area); }
});
if (typeof document.addEventListener === "function") {
  document.addEventListener("click", event => {
    if (!event.target.closest("#tools")) $("#tools").open = false;
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && $("#tools").open) {
      $("#tools").open = false;
      $("#tools summary").focus();
    }
  });
}
$("#area-refresh").addEventListener("click", () => { if (activeArea !== "grades") loadArea(activeArea); });
$("#refresh").addEventListener("click", () => activeArea === "grades" ? loadDashboard(true) : loadArea(activeArea));
$("#retry").addEventListener("click", () => start());
$("#login").addEventListener("click", async () => {
  $("#login").disabled = true;
  notice("Logging in to StudentVUE…");
  try {
    await request("/login", post);
    await loadDashboard(true);
    if (activeArea !== "grades") await loadArea(activeArea);
  }
  catch (error) { notice(error.message, true); }
  finally { $("#login").disabled = false; }
});
$("#signout").addEventListener("click", async () => {
  $("#signout").disabled = true;
  try {
    await request("/logout", post);
    location.replace("/login");
  } catch (error) {
    notice(error.message, false, true);
    $("#signout").disabled = false;
  }
});
async function start() {
  try {
    const health = await request("/health");
    hostedMode = health.app === "blueledger-web-v1";
    if (hostedMode) {
      $("#signout").hidden = false;
      if (!health.logged_in) { location.replace("/login"); return; }
    } else if (health.app !== "blueledger-v2") {
      notice("The server on this port is running an older version. Open the updated BlueLedger server.");
      const link = el("a", "Open BlueLedger", "button secondary");
      link.href = "http://127.0.0.1:8766/";
      $("#notice").append(link);
      return;
    }
    if (health.logged_in) await loadDashboard();
    else notice("Log in using your local StudentVUE credentials.", true);
  } catch (error) { notice("Could not reach the local server.", false, true); }
}
start();
let chartWidth = 0;
new ResizeObserver(entries => {
  const width = Math.round(entries[0].contentRect.width);
  if (width && width !== chartWidth) {
    chartWidth = width;
    if (data && !$("#dashboard").hidden) renderChart();
  }
}).observe($("#chart"));
