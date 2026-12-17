const { COMMIT_OPTIONS, BOT } = require("./constants");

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

function planReconcile({ tasks, items, now, windowDays }) {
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
  return { complete, create };
}

module.exports = {
  taskName,
  taskNotes,
  commitTypeOption,
  parseTaskNumber,
  isItemTask,
  relatedIssueNumber,
  planReconcile,
};
