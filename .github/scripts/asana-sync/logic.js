const { COMMIT_OPTIONS, BOT, USER_MAP } = require("./constants");

const taskName = (number, title) => `#${number} | ${title}`;

const taskNotes = (url, login) => `${url}\nOpened By: ${login}`;

function commitTypeOption(title) {
  const m = /^(\w+)(\([^)]*\))?!?:/.exec(title);
  return (m && COMMIT_OPTIONS[m[1].toLowerCase()]) || null;
}

function parseTaskNumber(name) {
  const m = /^#(\d+) \|/.exec(name || "");
  return m ? Number(m[1]) : null;
}

// The URL must end where the number ends, so /issues/12 never matches /issues/123.
function isItemTask(task, number, url) {
  if (parseTaskNumber(task.name) !== number) return false;
  return new RegExp(
    `${url.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?!\\d)`,
  ).test(task.notes || "");
}

function relatedIssueNumber(closingNumbers, body) {
  if (closingNumbers.length) return closingNumbers[0];
  const m = /\brefs\s+#(\d+)/i.exec(body || "");
  return m ? Number(m[1]) : null;
}

// Due dates are calendar days, and the network works on Eastern time.
const easternDate = (iso) =>
  new Date(iso).toLocaleDateString("en-CA", { timeZone: "America/New_York" });

// Fills only what is blank, so a value a person set is never overwritten.
function blankFields(task, item, withDue) {
  const out = {};
  if (!task.assignee && USER_MAP[item.login])
    out.assignee = USER_MAP[item.login];
  if (withDue && !task.due_on && item.closed_at)
    out.due_on = easternDate(item.closed_at);
  return out;
}

// Clears a due date only when it is the completion date this workflow wrote.
const reopenFields = (task) =>
  task.due_on &&
  task.completed_at &&
  easternDate(task.completed_at) === task.due_on
    ? { due_on: null }
    : {};

function planReconcile({ tasks, items, parents = new Map(), now, windowDays }) {
  const byNumber = new Map(items.map((i) => [i.number, i]));
  const complete = tasks.filter((t) => {
    const item = byNumber.get(parseTaskNumber(t.name));
    return (
      item &&
      item.state === "closed" &&
      isItemTask(t, item.number, item.html_url)
    );
  });
  const tasked = new Set(tasks.map((t) => parseTaskNumber(t.name)));
  const cutoff = now.getTime() - windowDays * 86400000;
  const create = items.filter(
    (i) =>
      i.state === "open" &&
      !(i.is_pr && i.draft) &&
      i.login !== BOT &&
      new Date(i.created_at).getTime() >= cutoff &&
      !tasked.has(i.number),
  );
  const assign = tasks.filter((t) => {
    const item = byNumber.get(parseTaskNumber(t.name));
    return (
      item &&
      item.state === "open" &&
      blankFields(t, item, false).assignee &&
      isItemTask(t, item.number, item.html_url)
    );
  });
  // Only a task with no parent moves, so one placed by hand stays put.
  const issueTask = (n) => {
    const item = byNumber.get(n);
    if (!item || item.is_pr) return undefined;
    return tasks.find((t) => isItemTask(t, n, item.html_url));
  };
  const nest = [];
  for (const [child, p] of parents) {
    const task = issueTask(child);
    const parent = issueTask(p);
    if (task && parent && !task.parent && byNumber.get(child).state === "open")
      nest.push({ task, parent });
  }
  return { complete, create, assign, nest };
}

module.exports = {
  taskName,
  taskNotes,
  commitTypeOption,
  parseTaskNumber,
  isItemTask,
  relatedIssueNumber,
  planReconcile,
  blankFields,
  reopenFields,
};
