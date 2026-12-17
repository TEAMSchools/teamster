const C = require("./constants");
const L = require("./logic");
const { findItemTasks } = require("./asana");

const PARENT = `query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    issue(number: $number) { parent { number repository { nameWithOwner } } }
  }
}`;

const SUB_ISSUES = `query($owner: String!, $repo: String!, $cursor: String) {
  repository(owner: $owner, name: $repo) {
    issues(states: OPEN, first: 100, after: $cursor) {
      pageInfo { hasNextPage endCursor }
      nodes { number parent { number repository { nameWithOwner } } }
    }
  }
}`;

const CLOSING_REFS = `query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      closingIssuesReferences(first: 10) { nodes { number repository { nameWithOwner } } }
    }
  }
}`;

function taskData(item, isPr, core) {
  const data = {
    name: L.taskName(item.number, item.title),
    notes: L.taskNotes(item.html_url, item.login),
  };
  const assignee = C.USER_MAP[item.login];
  if (assignee) data.assignee = assignee;
  else
    core.warning(
      `No Asana user for GitHub login ${item.login}; task left unassigned`,
    );
  // Asana will not create from memberships alone; the section is set after.
  data.projects = [C.PROJECT];
  data.custom_fields = {
    [C.TYPE_FIELD]: isPr ? C.TYPE_OPTIONS.pr : C.TYPE_OPTIONS.issue,
  };
  const commit = L.commitTypeOption(item.title);
  if (commit) data.custom_fields[C.COMMIT_FIELD] = commit;
  return data;
}

async function createInBacklog(asana, item, isPr, core) {
  const task = await asana.createTask(taskData(item, isPr, core));
  await asana.addToSection(C.SECTIONS.backlog, task.gid);
  return task;
}

const typeOf = (task) =>
  (task.custom_fields || []).find((f) => f.gid === C.TYPE_FIELD)?.enum_value
    ?.gid;

async function nestUnderIssue(ctx, item, prTaskGid) {
  const { github, context } = ctx;
  const { owner, repo } = context.repo;
  const res = await github.graphql(CLOSING_REFS, {
    owner,
    repo,
    number: item.number,
  });
  const closing = res.repository.pullRequest.closingIssuesReferences.nodes
    .filter((n) => n.repository?.nameWithOwner === `${owner}/${repo}`)
    .map((n) => n.number);
  const issueNumber = L.relatedIssueNumber(closing, item.body);
  if (issueNumber) await attachToIssue(ctx, prTaskGid, issueNumber, true);
}

// A sub-issue opening does not mean its parent's work started, so the parent stays put.
async function nestUnderParent(ctx, item, taskGid) {
  const { github, context } = ctx;
  const { owner, repo } = context.repo;
  const res = await github.graphql(PARENT, {
    owner,
    repo,
    number: item.number,
  });
  const parent = res.repository.issue.parent;
  if (parent && parent.repository?.nameWithOwner === `${owner}/${repo}`)
    await attachToIssue(ctx, taskGid, parent.number, false);
}

async function attachToIssue(ctx, childGid, issueNumber, moveParent) {
  const { context, core, asana, sleep } = ctx;
  const { owner, repo } = context.repo;
  const url = `https://github.com/${owner}/${repo}/issues/${issueNumber}`;
  const [parent] = (
    await findItemTasks(asana, issueNumber, url, { sleep })
  ).filter((t) => typeOf(t) === C.TYPE_OPTIONS.issue);
  if (!parent) {
    core.warning(`No Issue task for #${issueNumber}; task left top-level`);
    return;
  }
  if (!moveParent && parent.completed) return;
  await asana.setParent(childGid, parent.gid);
  if (moveParent && !parent.completed)
    await asana.addToSection(C.SECTIONS.inProgress, parent.gid);
}

async function onOpened(ctx, item, isPr) {
  const { asana, core, sleep } = ctx;
  const existing = await findItemTasks(asana, item.number, item.html_url, {
    retries: 0,
    sleep,
  });
  if (existing.length) {
    core.info(`#${item.number} already has a task; skipping`);
    return;
  }
  const task = await createInBacklog(asana, item, isPr, core);
  if (isPr) await nestUnderIssue(ctx, item, task.gid);
  else await nestUnderParent(ctx, item, task.gid);
}

async function setState(ctx, item, completed, section, lookup) {
  const { asana, core, sleep } = ctx;
  const tasks = await findItemTasks(asana, item.number, item.html_url, {
    ...lookup,
    sleep,
  });
  if (!tasks.length) core.warning(`No Asana task found for #${item.number}`);
  for (const t of tasks) {
    const fill = completed ? L.blankFields(t, item, true) : L.reopenFields(t);
    await asana.updateTask(t.gid, { completed, ...fill });
    await asana.addToSection(section, t.gid);
  }
}

async function reconcile(ctx) {
  const { github, context, core, asana, dryRun, sleep, now } = ctx;
  const listed = await github.paginate(github.rest.issues.listForRepo, {
    ...context.repo,
    state: "all",
    per_page: 100,
  });
  const items = listed.map((i) => ({
    number: i.number,
    html_url: i.html_url,
    title: i.title,
    state: i.state,
    login: i.user.login,
    created_at: i.created_at,
    closed_at: i.closed_at,
    is_pr: Boolean(i.pull_request),
    draft: Boolean(i.draft),
  }));
  const repoName = `${context.repo.owner}/${context.repo.repo}`;
  const parents = new Map();
  let cursor = null;
  do {
    const { issues } = (
      await github.graphql(SUB_ISSUES, { ...context.repo, cursor })
    ).repository;
    for (const n of issues.nodes)
      if (n.parent && n.parent.repository?.nameWithOwner === repoName)
        parents.set(n.number, n.parent.number);
    cursor = issues.pageInfo.hasNextPage ? issues.pageInfo.endCursor : null;
  } while (cursor);
  const tasks = await asana.listIncompleteProjectTasks();
  const plan = L.planReconcile({
    tasks,
    items,
    parents,
    now,
    windowDays: C.WINDOW_DAYS,
  });

  // The plan only sees open tasks; a completed task for an open item is not a missing one.
  const create = [];
  for (const item of plan.create) {
    const found = await findItemTasks(asana, item.number, item.html_url, {
      retries: 0,
      scan: false,
      sleep,
    });
    if (!found.length) create.push(item);
  }

  const byNumber = new Map(items.map((i) => [i.number, i]));
  const itemOf = (t) => byNumber.get(L.parseTaskNumber(t.name));
  const complete = plan.complete.map((t) => ({
    t,
    fill: L.blankFields(t, itemOf(t), true),
  }));
  const assign = plan.assign.map((t) => ({
    t,
    fill: L.blankFields(t, itemOf(t), false),
  }));
  const label = (verb, t, fill) =>
    [
      verb,
      fill.assignee && `assign ${itemOf(t).login}`,
      fill.due_on && `due ${fill.due_on}`,
    ]
      .filter(Boolean)
      .join(", ");

  await core.summary
    .addHeading(dryRun ? "Asana reconcile (dry run)" : "Asana reconcile")
    .addTable([
      [
        { data: "Action", header: true },
        { data: "Item", header: true },
      ],
      ...complete.map(({ t, fill }) => [label("complete", t, fill), t.name]),
      ...assign.map(({ t, fill }) => [label("fill", t, fill), t.name]),
      ...plan.nest.map(({ task, parent }) => [
        `nest under #${L.parseTaskNumber(parent.name)}`,
        task.name,
      ]),
      ...create.map((i) => ["create", L.taskName(i.number, i.title)]),
    ])
    .write();
  if (dryRun) return;

  for (const { t, fill } of complete) {
    await asana.updateTask(t.gid, { completed: true, ...fill });
    await asana.addToSection(C.SECTIONS.ready, t.gid);
  }
  for (const { t, fill } of assign) await asana.updateTask(t.gid, fill);
  for (const item of create)
    await createInBacklog(asana, item, item.is_pr, core);
  // A nest Asana refuses must not stop the rest of the run.
  for (const { task, parent } of plan.nest) {
    try {
      await asana.setParent(task.gid, parent.gid);
    } catch (e) {
      core.warning(`Could not nest ${task.name.split(" |")[0]}: ${e.message}`);
    }
  }
}

module.exports = async function run({
  github,
  context,
  core,
  asana,
  dryRun = false,
  sleep,
  now = new Date(),
}) {
  const ctx = { github, context, core, asana, dryRun, sleep, now };
  if (
    context.eventName === "schedule" ||
    context.eventName === "workflow_dispatch"
  ) {
    return reconcile(ctx);
  }
  const { action } = context.payload;
  const isPr = context.eventName === "pull_request";
  const raw = isPr ? context.payload.pull_request : context.payload.issue;
  const item = {
    number: raw.number,
    title: raw.title,
    html_url: raw.html_url,
    login: raw.user.login,
    draft: Boolean(raw.draft),
    body: raw.body,
    closed_at: raw.closed_at,
  };
  // These never get a task; a PR closed after going back to draft is completed by the weekly run.
  if (item.login === C.BOT || (isPr && item.draft)) return;
  if (action === "opened" || action === "ready_for_review")
    return onOpened(ctx, item, isPr);
  if (action === "closed")
    return setState(ctx, item, true, C.SECTIONS.ready, {});
  if (action === "reopened") {
    return setState(ctx, item, false, C.SECTIONS.backlog, {
      retries: 0,
      scan: false,
    });
  }
  core.info(`Nothing to do for ${context.eventName}.${action}`);
};
