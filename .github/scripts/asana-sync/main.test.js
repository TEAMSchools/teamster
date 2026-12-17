const { test } = require("node:test");
const assert = require("node:assert/strict");
const run = require("./main");
const C = require("./constants");

const repo = "https://github.com/TEAMSchools/teamster";

function fakeAsana(seed = []) {
  const tasks = seed.map((t) => ({
    completed: false,
    custom_fields: [],
    ...t,
  }));
  const calls = [];
  let next = 100;
  return {
    tasks,
    calls,
    searchByNumber: async (n) =>
      tasks.filter((t) => t.name.startsWith(`#${n} |`)),
    listIncompleteProjectTasks: async () => tasks.filter((t) => !t.completed),
    createTask: async (data) => {
      calls.push(["create", data]);
      const t = { gid: String(next++), completed: false, ...data };
      tasks.push(t);
      return t;
    },
    updateTask: async (gid, data) => calls.push(["update", gid, data]),
    addToSection: async (section, gid) => calls.push(["section", section, gid]),
    setParent: async (gid, parent) => calls.push(["parent", gid, parent]),
  };
}

function fakeCore() {
  const warnings = [];
  const rows = [];
  const summary = {
    addHeading: () => summary,
    addTable: (r) => (rows.push(...r), summary),
    addRaw: () => summary,
    write: async () => summary,
  };
  return {
    warnings,
    rows,
    warning: (m) => warnings.push(m),
    info: () => {},
    summary,
  };
}

function fakeGithub({
  closing = [],
  items = [],
  parent = null,
  subIssues = [],
} = {}) {
  const ref = (number) => ({
    number,
    repository: { nameWithOwner: "TEAMSchools/teamster" },
  });
  return {
    graphql: async (query) =>
      query.includes("issues(")
        ? {
            repository: {
              issues: {
                pageInfo: { hasNextPage: false, endCursor: null },
                nodes: subIssues.map(([number, p]) => ({
                  number,
                  parent: ref(p),
                })),
              },
            },
          }
        : query.includes("parent")
          ? { repository: { issue: { parent: parent && ref(parent) } } }
          : {
              repository: {
                pullRequest: {
                  closingIssuesReferences: {
                    nodes: closing.map((number) => ({
                      number,
                      repository: { nameWithOwner: "TEAMSchools/teamster" },
                    })),
                  },
                },
              },
            },
    paginate: async () => items,
    rest: { issues: { listForRepo: () => {} } },
  };
}

const ctx = (eventName, action, payload) => ({
  eventName,
  repo: { owner: "TEAMSchools", repo: "teamster" },
  payload: { action, ...payload },
});

const issue = (number, extra = {}) => ({
  number,
  title: `feat(x): issue ${number}`,
  html_url: `${repo}/issues/${number}`,
  user: { login: "cbini" },
  body: null,
  ...extra,
});

const pr = (number, extra = {}) => ({
  ...issue(number, { html_url: `${repo}/pull/${number}`, draft: false }),
  title: `fix(y): pr ${number}`,
  ...extra,
});

const issueTask = (number, extra = {}) => ({
  gid: `i${number}`,
  assignee: { gid: "6657200933414" },
  name: `#${number} | t`,
  notes: `${repo}/issues/${number}\ncbini`,
  custom_fields: [
    { gid: C.TYPE_FIELD, enum_value: { gid: C.TYPE_OPTIONS.issue } },
  ],
  ...extra,
});

const go = (
  asana,
  context,
  github = fakeGithub(),
  core = fakeCore(),
  extra = {},
) =>
  run({ github, context, core, asana, sleep: async () => {}, ...extra }).then(
    () => core,
  );

const creates = (asana) => asana.calls.filter((c) => c[0] === "create");

test("onOpened creates an issue task in Backlog with both Type fields", async () => {
  const asana = fakeAsana();
  await go(asana, ctx("issues", "opened", { issue: issue(7) }));
  const [[, data]] = creates(asana);
  assert.deepEqual(data, {
    name: "#7 | feat(x): issue 7",
    notes: `${repo}/issues/7\nOpened By: cbini`,
    assignee: C.USER_MAP.cbini,
    projects: [C.PROJECT],
    custom_fields: {
      [C.TYPE_FIELD]: C.TYPE_OPTIONS.issue,
      [C.COMMIT_FIELD]: C.COMMIT_OPTIONS.feat,
    },
  });
  assert.deepEqual(
    asana.calls.filter((c) => c[0] === "section"),
    [["section", C.SECTIONS.backlog, asana.tasks[0].gid]],
  );
});

test("onOpened skips when the item already has a task", async () => {
  const asana = fakeAsana([
    { gid: "p8", name: "#8 | x", notes: `${repo}/pull/8\nOpened By: cbini` },
  ]);
  await go(
    asana,
    ctx("pull_request", "ready_for_review", { pull_request: pr(8) }),
  );
  assert.equal(creates(asana).length, 0);
});

test("onOpened skips dependabot and draft PRs", async () => {
  const asana = fakeAsana();
  await go(
    asana,
    ctx("pull_request", "opened", {
      pull_request: pr(9, { user: { login: "dependabot[bot]" } }),
    }),
  );
  await go(
    asana,
    ctx("pull_request", "opened", { pull_request: pr(10, { draft: true }) }),
  );
  assert.equal(creates(asana).length, 0);
});

test("onOpened omits assignee for an unmapped login and warns", async () => {
  const asana = fakeAsana();
  const core = await go(
    asana,
    ctx("issues", "opened", {
      issue: issue(11, { user: { login: "someone" } }),
    }),
  );
  const [[, data]] = creates(asana);
  assert.equal("assignee" in data, false);
  assert.match(core.warnings.join(), /someone/);
});

test("onOpened nests a PR under its closing issue and moves it to In progress", async () => {
  const asana = fakeAsana([issueTask(20)]);
  await go(
    asana,
    ctx("pull_request", "opened", { pull_request: pr(21) }),
    fakeGithub({ closing: [20] }),
  );
  const created = asana.tasks.find((t) => t.name.startsWith("#21 |"));
  assert.deepEqual(
    asana.calls.filter((c) => c[0] !== "create"),
    [
      ["section", C.SECTIONS.backlog, created.gid],
      ["parent", created.gid, "i20"],
      ["section", C.SECTIONS.inProgress, "i20"],
    ],
  );
  assert.equal(created.custom_fields[C.TYPE_FIELD], C.TYPE_OPTIONS.pr);
});

test("onOpened falls back to Refs in the body", async () => {
  const asana = fakeAsana([issueTask(30)]);
  await go(
    asana,
    ctx("pull_request", "opened", {
      pull_request: pr(31, { body: "x\n\nRefs #30" }),
    }),
  );
  assert.ok(asana.calls.some((c) => c[0] === "parent" && c[2] === "i30"));
});

test("onOpened leaves PR top-level when the related task is not an Issue", async () => {
  const asana = fakeAsana([
    {
      gid: "p40",
      name: "#40 | t",
      notes: `${repo}/issues/40\nOpened By: cbini`,
      custom_fields: [
        { gid: C.TYPE_FIELD, enum_value: { gid: C.TYPE_OPTIONS.pr } },
      ],
    },
  ]);
  const core = await go(
    asana,
    ctx("pull_request", "opened", {
      pull_request: pr(41, { body: "Refs #40" }),
    }),
  );
  assert.equal(creates(asana).length, 1);
  assert.equal(
    asana.calls.some((c) => c[0] === "parent"),
    false,
  );
  assert.ok(core.warnings.length >= 1);
});

test("onOpened leaves PR top-level when the related issue has no task", async () => {
  const asana = fakeAsana();
  const core = await go(
    asana,
    ctx("pull_request", "opened", {
      pull_request: pr(43, { body: "Refs #42" }),
    }),
  );
  assert.equal(creates(asana).length, 1);
  assert.equal(
    asana.calls.some((c) => c[0] === "parent"),
    false,
  );
  assert.match(core.warnings.join(), /#42/);
});

test("onOpened does not move a completed parent", async () => {
  const asana = fakeAsana([issueTask(50, { completed: true })]);
  await go(
    asana,
    ctx("pull_request", "opened", { pull_request: pr(51) }),
    fakeGithub({ closing: [50] }),
  );
  assert.ok(asana.calls.some((c) => c[0] === "parent"));
  assert.equal(
    asana.calls.some(
      (c) => c[0] === "section" && c[1] === C.SECTIONS.inProgress,
    ),
    false,
  );
});

test("onClosed completes and moves every match to Ready", async () => {
  const asana = fakeAsana([
    issueTask(60),
    issueTask(60, { gid: "dup" }),
    issueTask(600),
  ]);
  await go(asana, ctx("issues", "closed", { issue: issue(60) }));
  assert.deepEqual(asana.calls, [
    ["update", "i60", { completed: true }],
    ["section", C.SECTIONS.ready, "i60"],
    ["update", "dup", { completed: true }],
    ["section", C.SECTIONS.ready, "dup"],
  ]);
});

test("onClosed fills a blank assignee and due date from the close", async () => {
  const asana = fakeAsana([issueTask(62, { assignee: null, due_on: null })]);
  await go(
    asana,
    ctx("issues", "closed", {
      issue: issue(62, { closed_at: "2026-12-10T03:22:07Z" }),
    }),
  );
  assert.deepEqual(asana.calls[0], [
    "update",
    "i62",
    { completed: true, assignee: "6657200933414", due_on: "2026-12-09" },
  ]);
});

test("onClosed warns and passes when no task matches", async () => {
  const asana = fakeAsana();
  const core = await go(
    asana,
    ctx("pull_request", "closed", { pull_request: pr(61) }),
  );
  assert.deepEqual(asana.calls, []);
  assert.match(core.warnings.join(), /#61/);
});

test("onReopened clears only a due date that matches the close, and fills nothing", async () => {
  const asana = fakeAsana([
    issueTask(71, {
      assignee: null,
      due_on: "2026-12-09",
      completed: true,
      completed_at: "2026-12-10T03:22:09Z",
    }),
    issueTask(71, {
      gid: "kept",
      assignee: null,
      due_on: "2026-12-20",
      completed: true,
      completed_at: "2026-12-10T03:22:09Z",
    }),
  ]);
  await go(
    asana,
    ctx("issues", "reopened", {
      issue: issue(71, { closed_at: "2026-12-10T03:22:07Z" }),
    }),
  );
  assert.deepEqual(
    asana.calls.filter((c) => c[0] === "update"),
    [
      ["update", "i71", { completed: false, due_on: null }],
      ["update", "kept", { completed: false }],
    ],
  );
});

test("onReopened marks incomplete and moves to Backlog", async () => {
  const asana = fakeAsana([issueTask(70, { completed: true })]);
  await go(asana, ctx("issues", "reopened", { issue: issue(70) }));
  assert.deepEqual(asana.calls, [
    ["update", "i70", { completed: false }],
    ["section", C.SECTIONS.backlog, "i70"],
  ]);
});

const now = new Date("2026-12-17T00:00:00Z");
const listed = [
  {
    number: 80,
    html_url: `${repo}/issues/80`,
    title: "fix: closed",
    state: "closed",
    closed_at: "2026-12-16T15:00:00Z",
    user: { login: "cbini" },
    created_at: "2026-12-01T00:00:00Z",
  },
  {
    number: 81,
    html_url: `${repo}/pull/81`,
    title: "feat: new",
    state: "open",
    user: { login: "cbini" },
    created_at: "2026-12-10T00:00:00Z",
    pull_request: {},
    draft: false,
  },
];

test("reconcile dry run writes the summary and changes nothing", async () => {
  const asana = fakeAsana([issueTask(80)]);
  const core = await go(
    asana,
    ctx("workflow_dispatch", undefined, {}),
    fakeGithub({ items: listed }),
    fakeCore(),
    { dryRun: true, now },
  );
  assert.deepEqual(asana.calls, []);
  const text = JSON.stringify(core.rows);
  assert.match(text, /#80/);
  assert.match(text, /#81/);
});

test("reconcile applies completions and creations when not a dry run", async () => {
  const asana = fakeAsana([issueTask(80)]);
  await go(
    asana,
    ctx("schedule", undefined, {}),
    fakeGithub({ items: listed }),
    fakeCore(),
    { dryRun: false, now },
  );
  assert.deepEqual(asana.calls.slice(0, 2), [
    ["update", "i80", { completed: true, due_on: "2026-12-16" }],
    ["section", C.SECTIONS.ready, "i80"],
  ]);
  const [[, data]] = creates(asana);
  assert.equal(data.name, "#81 | feat: new");
  assert.equal(data.custom_fields[C.TYPE_FIELD], C.TYPE_OPTIONS.pr);
  assert.equal(
    asana.calls.some((c) => c[0] === "parent"),
    false,
  );
});

test("reconcile does not recreate a task that exists but is completed", async () => {
  const asana = fakeAsana([
    {
      gid: "done81",
      name: "#81 | feat: new",
      notes: `${repo}/pull/81\nOpened By: cbini`,
      completed: true,
    },
  ]);
  await go(
    asana,
    ctx("schedule", undefined, {}),
    fakeGithub({ items: listed }),
    fakeCore(),
    { dryRun: false, now },
  );
  assert.equal(creates(asana).length, 0);
});

test("onOpened finds an existing task through the project scan when search lags", async () => {
  const asana = fakeAsana([
    { gid: "p90", name: "#90 | x", notes: `${repo}/pull/90\nOpened By: cbini` },
  ]);
  asana.searchByNumber = async () => [];
  await go(
    asana,
    ctx("pull_request", "ready_for_review", { pull_request: pr(90) }),
  );
  assert.equal(creates(asana).length, 0);
});

test("onOpened ignores closing refs from other repos", async () => {
  const asana = fakeAsana([issueTask(95)]);
  const github = fakeGithub();
  github.graphql = async () => ({
    repository: {
      pullRequest: {
        closingIssuesReferences: {
          nodes: [{ number: 95, repository: { nameWithOwner: "other/repo" } }],
        },
      },
    },
  });
  await go(
    asana,
    ctx("pull_request", "opened", { pull_request: pr(96) }),
    github,
  );
  assert.equal(
    asana.calls.some((c) => c[0] === "parent"),
    false,
  );
});

test("onClosed and onReopened skip dependabot and draft PRs", async () => {
  const asana = fakeAsana();
  const bot = pr(97, { user: { login: "dependabot[bot]" } });
  const core = await go(
    asana,
    ctx("pull_request", "closed", { pull_request: bot }),
  );
  await go(
    asana,
    ctx("pull_request", "closed", { pull_request: pr(98, { draft: true }) }),
    fakeGithub(),
    core,
  );
  await go(
    asana,
    ctx("pull_request", "reopened", { pull_request: bot }),
    fakeGithub(),
    core,
  );
  assert.deepEqual(asana.calls, []);
  assert.deepEqual(core.warnings, []);
});

test("reconcile leaves an open task's blank assignee alone", async () => {
  const asana = fakeAsana([
    {
      gid: "t81",
      name: "#81 | feat: new",
      notes: `${repo}/pull/81\nOpened By: cbini`,
      assignee: null,
    },
  ]);
  const core = await go(
    asana,
    ctx("schedule", undefined, {}),
    fakeGithub({ items: listed }),
    fakeCore(),
    { dryRun: false, now },
  );
  assert.equal(listed.find((i) => i.number === 81).state, "open");
  // A person clears an assignee to put a task back on the shared backlog.
  assert.equal(
    asana.calls.some((c) => c[1] === "t81"),
    false,
  );
  assert.doesNotMatch(JSON.stringify(core.rows), /assign/);
});

test("onOpened nests a sub-issue under its parent issue's task", async () => {
  const asana = fakeAsana([issueTask(90)]);
  await go(
    asana,
    ctx("issues", "opened", { issue: issue(91) }),
    fakeGithub({ parent: 90 }),
  );
  assert.deepEqual(
    asana.calls.filter((c) => c[0] === "parent"),
    [["parent", "100", "i90"]],
  );
  assert.equal(
    asana.calls.some(
      (c) => c[0] === "section" && c[1] === C.SECTIONS.inProgress,
    ),
    false,
  );
});

test("reconcile nests open sub-issue tasks under their parent's task", async () => {
  const items = [
    {
      number: 92,
      html_url: `${repo}/issues/92`,
      title: "p",
      state: "open",
      user: { login: "cbini" },
      created_at: "2026-01-01T00:00:00Z",
    },
    {
      number: 93,
      html_url: `${repo}/issues/93`,
      title: "c",
      state: "open",
      user: { login: "cbini" },
      created_at: "2026-01-01T00:00:00Z",
    },
  ];
  const seed = () => [
    issueTask(92, { parent: null }),
    issueTask(93, { parent: null }),
  ];
  const dry = fakeAsana(seed());
  const core = await go(
    dry,
    ctx("workflow_dispatch", undefined, {}),
    fakeGithub({ items, subIssues: [[93, 92]] }),
    fakeCore(),
    { dryRun: true, now },
  );
  assert.deepEqual(dry.calls, []);
  assert.match(JSON.stringify(core.rows), /nest under #92/);
  const live = fakeAsana(seed());
  await go(
    live,
    ctx("schedule", undefined, {}),
    fakeGithub({ items, subIssues: [[93, 92]] }),
    fakeCore(),
    { dryRun: false, now },
  );
  assert.deepEqual(
    live.calls.filter((c) => c[0] === "parent"),
    [["parent", "i93", "i92"]],
  );
});

test("a failed nest warns and still creates missing tasks", async () => {
  const items = [
    {
      number: 92,
      html_url: `${repo}/issues/92`,
      title: "p",
      state: "open",
      user: { login: "cbini" },
      created_at: "2026-01-01T00:00:00Z",
    },
    {
      number: 93,
      html_url: `${repo}/issues/93`,
      title: "c",
      state: "open",
      user: { login: "cbini" },
      created_at: "2026-01-01T00:00:00Z",
    },
    {
      number: 94,
      html_url: `${repo}/issues/94`,
      title: "feat: new",
      state: "open",
      user: { login: "cbini" },
      created_at: "2026-12-10T00:00:00Z",
    },
  ];
  const asana = fakeAsana([
    issueTask(92, { parent: null }),
    issueTask(93, { parent: null }),
  ]);
  asana.setParent = async () => {
    throw new Error("Asana POST setParent failed: 400");
  };
  const core = await go(
    asana,
    ctx("schedule", undefined, {}),
    fakeGithub({ items, subIssues: [[93, 92]] }),
    fakeCore(),
    { dryRun: false, now },
  );
  assert.equal(creates(asana).length, 1);
  assert.match(core.warnings.join(), /#93/);
});

test("onOpened does not nest a sub-issue under a completed parent task", async () => {
  const asana = fakeAsana([issueTask(95, { completed: true })]);
  await go(
    asana,
    ctx("issues", "opened", { issue: issue(96) }),
    fakeGithub({ parent: 95 }),
  );
  assert.equal(
    asana.calls.some((c) => c[0] === "parent"),
    false,
  );
});

test("onOpened ignores a sub-issue parent in another repository", async () => {
  const asana = fakeAsana([issueTask(97)]);
  const github = fakeGithub();
  github.graphql = async () => ({
    repository: {
      issue: {
        parent: {
          number: 97,
          repository: { nameWithOwner: "TEAMSchools/other" },
        },
      },
    },
  });
  await go(asana, ctx("issues", "opened", { issue: issue(98) }), github);
  assert.equal(
    asana.calls.some((c) => c[0] === "parent"),
    false,
  );
});
