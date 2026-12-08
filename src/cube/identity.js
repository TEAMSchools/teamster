"use strict";
const access = require("./access");

// The identity read: one viewer's dim_staff_cube_access row, their reportees,
// and the scope computation that turns them into a securityContext. The
// access-table dataset is an argument, not configuration: cube.js always passes
// PROD_ACCESS_DATASET, and only the opt-in identity.live.test.js passes a `zz_`
// dev copy. Nothing the server reads at runtime can redirect it, because `zz_`
// schemas are developer-writable and a redirected read would let anyone grant
// themselves whatever their own copy says. dim_locations and
// dim_staff_reporting_chain always stay on prod: a dev copy of the location
// universe would change every viewer's resolved abbreviations.
const PROD_ACCESS_DATASET = "kipptaf_marts";

// The domain-agnostic "universes" (all location abbreviations+regions, all
// distinct department groups) that access.computeAllowedAbbreviations /
// computeAllowedDepartmentGroups turn into per-viewer allow-lists. Uncached;
// cube.js caches it.
async function loadUniverses(bq, accessDataset) {
  const [locs] = await bq.query({
    query: "SELECT abbreviation, region_key FROM `kipptaf_marts.dim_locations`",
  });
  // A NULL department_group can't be in the universe, and `department_group IN
  // (...)` never matches NULL — so a staff member with a NULL department_group
  // is invisible to every remit-scoped PII policy (fail-closed). If such rows
  // appear, backfill a sentinel group upstream.
  const [deps] = await bq.query({
    query: `SELECT DISTINCT department_group FROM \`${accessDataset}.dim_staff_cube_access\` WHERE department_group IS NOT NULL`,
  });
  return {
    locations: locs.map((r) => ({
      abbreviation: r.abbreviation,
      region_key: r.region_key,
    })),
    deptGroups: deps.map((r) => r.department_group),
  };
}

// Resolves one email to an enriched securityContext (access.js
// buildSecurityContext output, including `groups`). Throws on a BigQuery error;
// the caller fails closed and caches.
async function resolveIdentity(bq, email, universes, accessDataset) {
  const [rows] = await bq.query({
    query: `SELECT * FROM \`${accessDataset}.dim_staff_cube_access\` WHERE google_email = @email ORDER BY staff_key LIMIT 1`,
    params: { email },
  });
  const row = rows[0] ?? null;
  let reporteeStaffKeys = [];
  if (row?.staff_key) {
    const [rc] = await bq.query({
      query:
        "SELECT reportee_staff_key FROM `kipptaf_marts.dim_staff_reporting_chain` WHERE manager_staff_key = @k",
      params: { k: row.staff_key },
    });
    reporteeStaffKeys = rc.map((r) => r.reportee_staff_key);
  }
  const baseStaffAbbreviations = access.computeAllowedAbbreviations(
    row?.staff_location_scope,
    row?.legal_entity_region_key,
    row?.location_abbreviation,
    universes.locations,
  );
  const baseStudentAbbreviations = access.computeAllowedAbbreviations(
    row?.student_location_scope,
    row?.legal_entity_region_key,
    row?.location_abbreviation,
    universes.locations,
  );
  // additional_location_grants (dim_staff_cube_access) is one struct per
  // live individual-exception location grant, unioned in on top of the base
  // scope once per axis — each grant carries its own includes_staff_data /
  // includes_student_data, so the two axes widen independently. See
  // access.js's unionAdditionalGrants / buildGroups docs.
  const allowedAbbreviations = access.unionAdditionalGrants(
    baseStaffAbbreviations,
    row?.additional_location_grants,
    universes.locations,
    { axis: "staff" },
  );
  const allowedStudentAbbreviations = access.unionAdditionalGrants(
    baseStudentAbbreviations,
    row?.additional_location_grants,
    universes.locations,
    { axis: "student" },
  );
  const allowedDepartmentGroups = access.computeAllowedDepartmentGroups(
    row?.staff_department_scope,
    row?.department_group,
    universes.deptGroups,
  );
  return access.buildSecurityContext(
    row,
    reporteeStaffKeys,
    allowedAbbreviations,
    allowedDepartmentGroups,
    allowedStudentAbbreviations,
  );
}

module.exports = { PROD_ACCESS_DATASET, loadUniverses, resolveIdentity };
