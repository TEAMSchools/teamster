"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const access = require("./access");
const identity = require("./identity");

// Fake BigQuery client: records every query string and answers by substring,
// the same way cube.test.js's stubBigQueryExports does.
function fakeBigQuery(answer) {
  const queries = [];
  return {
    queries,
    async query(opts) {
      queries.push(opts.query);
      return answer(opts);
    },
  };
}

test("resolveIdentity: access row and department universe come from the given dataset; locations and reporting chain stay on kipptaf_marts", async () => {
  const bq = fakeBigQuery(({ query }) => {
    if (query.includes("dim_staff_reporting_chain")) return [[]];
    if (query.includes("dim_locations")) {
      return [[{ abbreviation: "ABC", region_key: "R1" }]];
    }
    if (query.includes("DISTINCT department_group")) return [[]];
    return [[{ staff_key: "dev-copy-staff", staff_location_scope: "school" }]];
  });

  const dataset = "zz_dev_kipptaf_marts";
  const universes = await identity.loadUniverses(bq, dataset);
  await identity.resolveIdentity(
    bq,
    "dev-copy@apps.teamschools.org",
    universes,
    dataset,
  );

  const accessQueries = bq.queries.filter((q) =>
    q.includes("dim_staff_cube_access"),
  );
  assert.equal(accessQueries.length, 2);
  for (const q of accessQueries) {
    assert.ok(q.includes("`zz_dev_kipptaf_marts.dim_staff_cube_access`"), q);
  }
  const prodQueries = bq.queries.filter(
    (q) =>
      q.includes("dim_locations") || q.includes("dim_staff_reporting_chain"),
  );
  assert.equal(prodQueries.length, 2);
  for (const q of prodQueries) {
    assert.ok(q.includes("kipptaf_marts."), q);
    assert.ok(!q.includes("zz_"), q);
  }
});

test("resolveIdentity: an email with no access row resolves to default-deny, not a throw", async () => {
  const bq = fakeBigQuery(() => [[]]);
  const universes = await identity.loadUniverses(
    bq,
    identity.PROD_ACCESS_DATASET,
  );
  const ctx = await identity.resolveIdentity(
    bq,
    "no-row@apps.teamschools.org",
    universes,
    identity.PROD_ACCESS_DATASET,
  );
  assert.deepEqual(ctx, access.buildSecurityContext(null, []));
});
