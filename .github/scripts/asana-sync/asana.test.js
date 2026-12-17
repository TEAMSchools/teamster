const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createAsana, findItemTasks } = require("./asana");

const repo = "https://github.com/TEAMSchools/teamster";

function fakeFetch(responses) {
  const calls = [];
  const impl = async (url, init) => {
    calls.push({ url, init });
    const r = responses.shift();
    return {
      ok: r.status >= 200 && r.status < 300,
      status: r.status,
      headers: { get: (h) => (r.headers || {})[h.toLowerCase()] ?? null },
      json: async () => r.body,
    };
  };
  return { impl, calls };
}

test("request retries once on 429 and throws on 500", async () => {
  const slept = [];
  const sleep = async (ms) => slept.push(ms);
  const ok = fakeFetch([
    { status: 429, headers: { "retry-after": "2" }, body: {} },
    { status: 200, body: { data: { gid: "1" } } },
  ]);
  const asana = createAsana("t", { fetchImpl: ok.impl, sleep });
  assert.deepEqual(await asana.request("GET", "/tasks/1"), { gid: "1" });
  assert.deepEqual(slept, [2000]);
  assert.equal(ok.calls[1].init.headers.Authorization, "Bearer t");

  const bad = fakeFetch([
    { status: 500, body: { errors: [{ message: "boom" }] } },
  ]);
  const asana2 = createAsana("t", { fetchImpl: bad.impl, sleep });
  await assert.rejects(asana2.request("GET", "/tasks/1"), /500.*boom/);
});

test("request wraps the body in data", async () => {
  const f = fakeFetch([{ status: 201, body: { data: { gid: "9" } } }]);
  const asana = createAsana("t", { fetchImpl: f.impl });
  await asana.createTask({ name: "x" });
  assert.deepEqual(JSON.parse(f.calls[0].init.body), { data: { name: "x" } });
});

test("listIncompleteProjectTasks follows next_page", async () => {
  const f = fakeFetch([
    {
      status: 200,
      body: { data: [{ gid: "a" }], next_page: { offset: "OFF" } },
    },
    { status: 200, body: { data: [{ gid: "b" }], next_page: null } },
  ]);
  const asana = createAsana("t", { fetchImpl: f.impl });
  const tasks = await asana.listIncompleteProjectTasks();
  assert.deepEqual(
    tasks.map((t) => t.gid),
    ["a", "b"],
  );
  assert.match(f.calls[1].url, /offset=OFF/);
  assert.match(f.calls[0].url, /completed_since=now/);
});

function fakeAsana({ search = [], scan = [] }) {
  const calls = { search: 0, scan: 0 };
  return {
    calls,
    searchByNumber: async () => {
      calls.search++;
      return typeof search === "function" ? search(calls.search) : search;
    },
    listIncompleteProjectTasks: async () => {
      calls.scan++;
      return scan;
    },
  };
}

test("findItemTasks filters search results", async () => {
  const url = `${repo}/issues/12`;
  const asana = fakeAsana({
    search: [
      { gid: "x", name: "#12 | a", notes: url },
      { gid: "y", name: "#123 | a", notes: `${repo}/issues/123` },
    ],
  });
  const found = await findItemTasks(asana, 12, url, { sleep: async () => {} });
  assert.deepEqual(
    found.map((t) => t.gid),
    ["x"],
  );
  assert.equal(asana.calls.scan, 0);
});

test("findItemTasks falls back to project scan when search is empty", async () => {
  const url = `${repo}/pull/12`;
  let sleeps = 0;
  const asana = fakeAsana({
    search: [],
    scan: [
      { gid: "s", name: "#12 | a", notes: url },
      { gid: "t", name: "#13 | a", notes: `${repo}/pull/13` },
    ],
  });
  const found = await findItemTasks(asana, 12, url, {
    retries: 3,
    delayMs: 5,
    sleep: async () => sleeps++,
  });
  assert.deepEqual(
    found.map((t) => t.gid),
    ["s"],
  );
  assert.equal(asana.calls.search, 4);
  assert.equal(sleeps, 3);
});

test("findItemTasks with scan false skips the project scan", async () => {
  const asana = fakeAsana({ search: [] });
  const found = await findItemTasks(asana, 12, `${repo}/issues/12`, {
    retries: 0,
    scan: false,
    sleep: async () => {},
  });
  assert.deepEqual(found, []);
  assert.equal(asana.calls.scan, 0);
});

test("searchByNumber asks for 100 results", async () => {
  const f = fakeFetch([{ status: 200, body: { data: [] } }]);
  await createAsana("t", { fetchImpl: f.impl }).searchByNumber(12);
  assert.match(f.calls[0].url, /[?&]limit=100(&|$)/);
});
