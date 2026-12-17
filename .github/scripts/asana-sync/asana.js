const { WORKSPACE, PROJECT } = require("./constants");
const { isItemTask } = require("./logic");

const BASE = "https://app.asana.com/api/1.0";
const TASK_FIELDS =
  "name,notes,completed,completed_at,assignee.gid,due_on,parent.gid,custom_fields.gid,custom_fields.enum_value.gid";
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

function createAsana(token, { fetchImpl = fetch, sleep = wait } = {}) {
  async function send(method, path, body) {
    return fetchImpl(`${BASE}${path}`, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: body === undefined ? undefined : JSON.stringify({ data: body }),
    });
  }

  async function raw(method, path, body) {
    let res = await send(method, path, body);
    if (res.status === 429) {
      await sleep(Number(res.headers.get("retry-after") || 1) * 1000);
      res = await send(method, path, body);
    }
    const json = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = (json.errors || []).map((e) => e.message).join("; ");
      throw new Error(`Asana ${method} ${path} failed: ${res.status} ${msg}`);
    }
    return json;
  }

  const request = async (method, path, body) =>
    (await raw(method, path, body)).data;

  return {
    request,
    createTask: (data) => request("POST", "/tasks", data),
    updateTask: (gid, data) => request("PUT", `/tasks/${gid}`, data),
    addToSection: (section, task) =>
      request("POST", `/sections/${section}/addTask`, { task }),
    setParent: (task, parent) =>
      request("POST", `/tasks/${task}/setParent`, { parent }),
    searchByNumber: (number) =>
      request(
        "GET",
        `/workspaces/${WORKSPACE}/tasks/search?text=${number}&limit=100&opt_fields=${TASK_FIELDS}`,
      ),
    async listIncompleteProjectTasks() {
      const tasks = [];
      let offset = null;
      do {
        const q = `completed_since=now&limit=100&opt_fields=${TASK_FIELDS}${offset ? `&offset=${offset}` : ""}`;
        const page = await raw("GET", `/projects/${PROJECT}/tasks?${q}`);
        tasks.push(...page.data);
        offset = page.next_page ? page.next_page.offset : null;
      } while (offset);
      return tasks;
    },
  };
}

// Search can lag task creation, so retry, then scan the project's open tasks.
async function findItemTasks(
  asana,
  number,
  url,
  { retries = 3, delayMs = 10000, scan = true, sleep = wait } = {},
) {
  const match = (tasks) => tasks.filter((t) => isItemTask(t, number, url));
  for (let attempt = 0; ; attempt++) {
    const found = match(await asana.searchByNumber(number));
    if (found.length) return found;
    if (attempt >= retries) break;
    await sleep(delayMs);
  }
  return scan ? match(await asana.listIncompleteProjectTasks()) : [];
}

module.exports = { createAsana, findItemTasks };
