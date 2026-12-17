const { test } = require("node:test");
const assert = require("node:assert/strict");
const {
  taskName,
  taskNotes,
  commitTypeOption,
  parseTaskNumber,
  isItemTask,
  relatedIssueNumber,
  planReconcile,
} = require("./logic");

const repo = "https://github.com/TEAMSchools/teamster";

test("taskName and taskNotes match the Zap shape", () => {
  assert.equal(taskName(6861, "feat(x): y"), "#6861 | feat(x): y");
  assert.equal(
    taskNotes(`${repo}/issues/6861`, "anthonygwalters"),
    `${repo}/issues/6861\nOpened By: anthonygwalters`,
  );
});

test("commitTypeOption maps prefixes", () => {
  assert.equal(commitTypeOption("feat(fldoe): x"), "1209611337484665");
  assert.equal(commitTypeOption("fix!: x"), "1209611337484664");
  assert.equal(commitTypeOption("Feat: x"), "1209611337484665");
  assert.equal(commitTypeOption("Bump foo"), null);
  assert.equal(commitTypeOption("wip(x): y"), null);
});

test("isItemTask rejects prefix collisions and foreign URLs", () => {
  const url = `${repo}/issues/12`;
  assert.equal(
    isItemTask(
      { name: "#123 | a", notes: `${repo}/issues/123\nOpened By: x` },
      12,
      url,
    ),
    false,
  );
  assert.equal(
    isItemTask({ name: "#12 | a", notes: "manual" }, 12, url),
    false,
  );
  assert.equal(
    isItemTask({ name: "#12 | a", notes: `${url}\nx` }, 12, url),
    true,
  );
});

test("isItemTask does not let /issues/12 match a /issues/123 URL", () => {
  const url = `${repo}/issues/12`;
  assert.equal(
    isItemTask({ name: "#12 | a", notes: `${repo}/issues/123` }, 12, url),
    false,
  );
});

test("parseTaskNumber", () => {
  assert.equal(parseTaskNumber("#6858 | x"), 6858);
  assert.equal(parseTaskNumber("Check VPC-SC"), null);
});

test("relatedIssueNumber prefers closing refs", () => {
  assert.equal(relatedIssueNumber([6829], "Refs #1"), 6829);
  assert.equal(relatedIssueNumber([], "Fixes nothing.\n\nRefs #3710"), 3710);
  assert.equal(relatedIssueNumber([], "refs #42"), 42);
  assert.equal(relatedIssueNumber([], null), null);
});

test("planReconcile completes closed items and creates recent missing ones", () => {
  const now = new Date("2026-12-17T00:00:00Z");
  const daysAgo = (d) => new Date(now - d * 86400000).toISOString();
  const item = (number, extra) => ({
    number,
    html_url: `${repo}/issues/${number}`,
    title: `t${number}`,
    state: "open",
    login: "cbini",
    created_at: daysAgo(5),
    is_pr: false,
    draft: false,
    ...extra,
  });
  const items = [
    item(10, { state: "closed" }),
    item(11),
    item(12),
    item(13, { created_at: daysAgo(40) }),
    item(14, { is_pr: true, draft: true, html_url: `${repo}/pull/14` }),
    item(15, { login: "dependabot[bot]" }),
    item(16, { state: "closed" }),
  ];
  const task = (n, notes) => ({ gid: `g${n}`, name: `#${n} | t`, notes });
  const tasks = [
    task(10, `${repo}/issues/10\nOpened By: cbini`),
    task(11, `${repo}/issues/11\ncbini`),
    task(16, "hand-made"),
  ];
  const plan = planReconcile({ tasks, items, now, windowDays: 30 });
  assert.deepEqual(
    plan.complete.map((t) => t.gid),
    ["g10"],
  );
  assert.deepEqual(
    plan.create.map((i) => i.number),
    [12],
  );
});
