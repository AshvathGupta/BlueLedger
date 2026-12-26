const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function createDashboard() {
  const element = { value: '', addEventListener() {} };
  const context = vm.createContext({
    document: { querySelector: () => element },
    fetch: () => new Promise(() => {}),
    ResizeObserver: class { observe() {} },
    console
  });
  vm.runInContext(fs.readFileSync('dashboard.js', 'utf8'), context);
  const run = code => vm.runInContext(code, context);
  run(`data = { classes: [{ id: 'c', grades: { q: { grade: 'B+', score: 88 } },
    details: { q: { categories: [
      { name: 'Exams', weight: 60, earned: 80, possible: 100 },
      { name: 'Homework', weight: 40, earned: 100, possible: 100 }
    ], assignments: [] } } }] }; courseId = 'c'; periodId = 'q';`);
  return run;
}

test('replacing an existing score uses the category weight without double counting', () => {
  const run = createDashboard();
  const result = run(`assignmentEdits.set(0, { assignment: { category: 'Exams',
    earned: 10, possible: 20 }, earned: 20, possible: 20 }); projectGrade(false).value`);
  assert.equal(result, 94);
});

test('an ungraded assignment adds points to its category', () => {
  const run = createDashboard();
  const result = run(`assignmentEdits.set(0, { assignment: { category: 'Exams',
    earned: null, possible: 20 }, earned: 20, possible: 20 }); projectGrade(false).value`);
  assert.ok(Math.abs(result - 90) < 0.000001);
});

test('a preview replaces its prior score and leaves source data intact', () => {
  const run = createDashboard();
  run(`assignmentEdits.set(0, { assignment: { category: 'Exams', earned: 10, possible: 20 },
    earned: 15, possible: 20 });`);
  assert.equal(run(`projectGrade(false, { assignment: { index: 0, category: 'Exams',
    earned: 10, possible: 20 }, earned: 20, possible: 20 }).value`), 94);
  assert.equal(run('details().categories[0].earned'), 80);
  assert.equal(run('assignmentEdits.get(0).earned'), 15);
});

test('multiple assignment scores combine with category weights', () => {
  const run = createDashboard();
  const value = run(`assignmentEdits.set(0, { assignment: { category: 'Exams',
    earned: 10, possible: 20 }, earned: 20, possible: 20 });
    assignmentEdits.set(1, { assignment: { category: 'Homework', earned: 20, possible: 20 },
    earned: 10, possible: 20 }); projectGrade().value`);
  assert.equal(value, 90);
});

test('grade labels handle leading zeroes and ordinal suffixes', () => {
  const run = createDashboard();
  assert.equal(run('["01","02","03","09","10","11","12","KG"].map(gradeLabel).join(",")'),
    '1st grade,2nd grade,3rd grade,9th grade,10th grade,11th grade,12th grade,Kindergarten');
});

function createHistoryDashboard() {
  const run = createDashboard();
  run(`
    class Item {
      constructor() { this.children = []; this.value = ""; }
      append(...items) { this.children.push(...items); }
      replaceChildren(...items) { this.children = items; }
      setAttribute(key, value) { this[key] = value; }
      addEventListener(type, fn) { this[type] = fn; }
      after(shell) { this.shell = shell; }
      get options() { return this.children; }
      get selectedOptions() { return this.children.filter(o => o.value === this.value); }
      dispatchEvent(event) { this[event.type](); }
      focus() { document.activeElement = this; }
    }
    document.createElement = document.createDocumentFragment = () => new Item();
    class Option extends Item {
      constructor(label, value) { super(); this.value = value; this.textContent = label; }
      get selected() { return grade.value === this.value; }
    }
    class Event { constructor(type) { this.type = type; } }
    const root = new Item();
    const record = { transcriptMatched: true, terms: [
      { year: "2025", grade: "09", name:"S1", courses: [{ title: "Trigonometry", level:"High School", mark:"B", earned:"10", weightCode:"PS" }] },
      { year: "2025", grade: "10", name:"Q1", courses: [{ title: "AP Biology", level:"High School", mark:"A", earned:"5" }] }
    ] };
    let grade;
    const create = document.createElement;
    document.createElement = tag => tag === "select" ? (grade = new Item()) : create();
  `);
  return run;
}

test('GPA opens separately with reported scores and weighted courses, then returns to Grades', async () => {
  const run = createHistoryDashboard();
  await run(`
    const nodes = {};
    document.querySelector = key => nodes[key] ??= new Item();
    document.querySelectorAll = () => [];
    record.gpas = [{label:"Cum GPA", score:"3.100"}, {label:"Weighted GPA", score:"3.400"}];
    let endpoint;
    request = async path => { endpoint = path; return record; };
    showArea("gpa");
    Promise.resolve();
  `);
  assert.equal(run('endpoint'), '/course-history');
  assert.equal(run('$("#dashboard").hidden'), true);
  assert.equal(run('$("#area-title").textContent'), 'GPA');
  assert.equal(run('$("#area-content").children[0].children.map(c => c.children[1].textContent).join(",")'), '3.100,3.400');
  assert.equal(run('$("#area-content").children.at(-1).children.length'), 1);
  assert.equal(run('grade.options.length'), 2);
  assert.equal(run('showArea("grades"); $("#dashboard").hidden'), false);
  assert.equal(run('$("#area-view").hidden'), true);
  assert.equal(run('$("#refresh").hidden'), false);
});

test('history uses grade level, search, and validated transcript codes independently', () => {
  const run = createHistoryDashboard();
  run(`
    renderHistory(root, record);
    const [views, note, tools, list] = root.children;
    const [search, filter, count] = tools.children;
    const [trigger, menu] = filter.shell.children;
  `);
  assert.equal(run('count.textContent'), '2 course entries');
  assert.equal(run('list.children[0].children[0].children[0].textContent'), '10th grade · Quarter 1');
  assert.equal(run('menu.children[2].click(); count.textContent'), '1 course entry');
  assert.equal(run('trigger["aria-label"]'), 'Grade level, 9th grade');
  assert.equal(run('menu.children[2]["aria-selected"]'), 'true');
  assert.equal(run('search.value = "bio"; search.input(); count.textContent'), '0 course entries');
  assert.equal(run('views.children[1].textContent'), 'Weighted courses · 1');
  run('menu.children[0].click()');
  assert.equal(run('views.children[1].click(); count.textContent'), '1 course entry');
  assert.match(run('note.textContent'), /10 of 15 completed credits/);
  assert.equal(run('root.replaceChildren(); record.transcriptMatched = false; renderHistory(root, record); root.children[0].children.length'), 1);
  assert.equal(run(`
    root.replaceChildren();
    record.calculations = [{label: "Weighted GPA", rows: [{title: "Art", bonus: "0"}]}];
    renderHistory(root, record);
    root.children[0].children[1].textContent
  `), 'Weighted GPA');
});
