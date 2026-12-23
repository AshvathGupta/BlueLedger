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
