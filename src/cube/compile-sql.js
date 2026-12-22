// Compile one Cube REST query to BigQuery SQL offline, through the same gateway
// path as Cube's /sql endpoint (normalize, access policies, plan). Used by
// tests/cube/test_cube_dry_run.py. cube.js is not loaded: its auth hooks call
// BigQuery, so the caller passes the security context and groups directly.
// Usage: echo '{"query": {...}, "securityContext": {...}}' | node compile-sql.js <modelDir>
// Prints {"sql": "<BigQuery SQL with params inlined>"}. Given "queries": [...]
// in place of "query", it prints {"sqls": [...]} in the same order; cube-match
// fingerprints measures this way.
process.env.CUBEJS_DEV_MODE ??= "false";
const path = require("path");
const { CubejsServerCore } = require(
  path.join(__dirname, "node_modules", "@cubejs-backend", "server-core"),
);

// Every param is a string literal; Cube wraps typed params in CAST(? AS ...).
function inlineParams(sql, params) {
  let i = 0;
  return sql.replace(/\?/g, () => {
    if (i >= params.length) throw new Error("more ? than params");
    return `'${String(params[i++]).replace(/\\/g, "\\\\").replace(/'/g, "\\'")}'`;
  });
}

async function main() {
  const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
  const core = new CubejsServerCore({
    // Cube joins schemaPath onto the cwd, so an absolute path compiles nothing.
    schemaPath: path.relative(
      process.cwd(),
      path.resolve(process.argv[2] || path.join(__dirname, "model")),
    ),
    driverFactory: () => ({ type: "bigquery" }),
    devServer: false,
    apiSecret: "offline-compile",
    logger: () => {},
    contextToGroups: ({ securityContext }) => securityContext.groups || [],
  });
  const compileOne = async (query) => {
    let payload;
    await core.apiGateway().sql({
      query,
      context: { securityContext: input.securityContext, requestId: "dry-run" },
      res: (body) => {
        payload = body;
      },
    });
    if (!payload || payload.error) {
      throw new Error(payload ? payload.error : "no response");
    }
    const [sql, params] = payload.sql.sql;
    return inlineParams(sql, params);
  };
  // `queries` compiles many in 1 model load: {"sqls": [...]}, in order. One at
  // a time: about 15 concurrent compiles get the process killed by SIGTERM.
  let out;
  if (input.queries) {
    const sqls = [];
    for (const query of input.queries) sqls.push(await compileOne(query));
    out = { sqls };
  } else {
    out = { sql: await compileOne(input.query) };
  }
  // The server core keeps timers alive; exit once the SQL is flushed.
  process.stdout.write(JSON.stringify(out), () => process.exit(0));
}

main().catch((e) => {
  process.stderr.write(`compile failed: ${e.message}\n`);
  process.exit(1);
});
