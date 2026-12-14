"use strict";
// Opt-in live check of a change to dim_staff_cube_access before it reaches
// prod. Build the mart into your dev schema, then from src/cube run:
//
//   CUBE_LIVE_ACCESS_DATASET=zz_<you>_kipptaf_marts \
//   CUBE_LIVE_EMAILS=a@apps.teamschools.org,b@apps.teamschools.org \
//   node --test identity.live.js
//
// It resolves each email against your dev copy with your own ADC login and
// prints the resulting security context, one JSON line per email. Output holds
// staff emails and scopes: keep it in your terminal. It checks the resolved
// scope, not view queries; view access policies read only that context.
// The file name is deliberately not *.test.js: `node --test` with no arguments
// (`npm test`, CI) never picks it up, even when CUBE_LIVE_ACCESS_DATASET is in
// your shell. Run by name without the variable, it is skipped. The server
// never reads these variables.
const test = require("node:test");
const assert = require("node:assert/strict");
const identity = require("./identity");

const dataset = process.env.CUBE_LIVE_ACCESS_DATASET;
const emails = (process.env.CUBE_LIVE_EMAILS ?? "")
  .split(",")
  .map((e) => e.trim())
  .filter(Boolean);

test(
  "live: resolve emails against a dev copy of dim_staff_cube_access",
  {
    skip: dataset
      ? false
      : "set CUBE_LIVE_ACCESS_DATASET and CUBE_LIVE_EMAILS to run",
  },
  async () => {
    // Only a developer dev copy: this reads identity from whatever dataset is
    // named, so refuse anything else before a client exists.
    assert.match(
      dataset,
      /^zz_[a-z0-9_]+$/,
      "CUBE_LIVE_ACCESS_DATASET must be a zz_ dev dataset, e.g. zz_<you>_kipptaf_marts",
    );
    assert.ok(
      emails.length > 0,
      "CUBE_LIVE_EMAILS must list at least one email, comma-separated",
    );

    const { BigQuery } = require("@google-cloud/bigquery");
    const bq = new BigQuery({ projectId: "teamster-332318" });
    const universes = await identity.loadUniverses(bq, dataset);
    for (const email of emails) {
      const ctx = await identity.resolveIdentity(bq, email, universes, dataset);
      console.log(JSON.stringify({ email, ...ctx }));
    }
  },
);
