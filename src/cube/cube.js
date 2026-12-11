const access = require("./access");
const jwt = require("jsonwebtoken");
// CubejsHandlerError carries an HTTP status Cube's api-gateway honors; a bare
// Error from checkAuth becomes a 500. Resolved transitively from the bundled
// @cubejs-backend/server (not pinned in package.json, to avoid version skew).
const { CubejsHandlerError } = require("@cubejs-backend/api-gateway");

const identity = require("./identity");

const groupCache = new Map(); // email → { ctx, expiresAt }

// Identity reads always use kipptaf_marts; CUBE_ACCESS_DATASET is no longer
// read. Say so when it is still set, so a stale local dotenv line does not pass
// for a test of a dev copy.
if (process.env.CUBE_ACCESS_DATASET) {
  console.warn(
    JSON.stringify({
      event: "cube_access_dataset_unused",
      message:
        "CUBE_ACCESS_DATASET is no longer read; identity reads use kipptaf_marts. To test a dev copy of dim_staff_cube_access, run identity.live.js (see docs/guides/cube.md).",
    }),
  );
}

// Keyless auth without a service account is direct federation. Queries work,
// but the BigQuery driver signs export links as a service account, so every
// pre-aggregation build would fail with "Cannot sign data without
// `client_email`", far from its cause.
if (process.env.GCP_POOL_AUDIENCE && !process.env.GCP_SERVICE_ACCOUNT_EMAIL) {
  console.warn(
    JSON.stringify({
      event: "cube_gcp_service_account_missing",
      message:
        "GCP_POOL_AUDIENCE is set but GCP_SERVICE_ACCOUNT_EMAIL is not. Pre-aggregation builds cannot sign export-bucket links without a service account. Set GCP_SERVICE_ACCOUNT_EMAIL on this environment.",
    }),
  );
}

// Global (not per-email) cache of the "universes" computeAllowedAbbreviations
// / computeAllowedDepartmentGroups need: every location abbreviation+region
// and every distinct department_group. Same midnight-ET expiry as
// groupCache — one shared entry, not one per viewer.
// Latched so the ADC-fallback notice is emitted once per process, not once per
// identity-resolution cache miss.
let adcFallbackWarned = false;
let universeCache = null; // { data: { locations: [...], deptGroups: [...] }, expiresAt }

function nextMidnightEastern() {
  const now = new Date();
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      hour: "numeric",
      minute: "numeric",
      second: "numeric",
      hour12: false,
    })
      .formatToParts(now)
      .filter(({ type }) => type !== "literal")
      .map(({ type, value }) => [type, +value]),
  );
  const msElapsedToday =
    (parts.hour * 3600 + parts.minute * 60 + parts.second) * 1000 +
    now.getMilliseconds();
  return now.getTime() + (24 * 60 * 60 * 1000 - msElapsedToday);
}

// All pure access-resolution logic (buildGroups, buildSecurityContext, the
// allow-list computations) lives in access.js, and the identity read lives in
// identity.js (both unit-tested). cube.js owns the BigQuery client and the
// caches below, and always reads the prod access table.

// The location and department universes, cached globally (not per-email)
// until next midnight ET.
async function loadUniverses(bq) {
  if (universeCache && universeCache.expiresAt > Date.now())
    return universeCache.data;
  const data = await identity.loadUniverses(bq, identity.PROD_ACCESS_DATASET);
  universeCache = { data, expiresAt: nextMidnightEastern() };
  return data;
}

// Resolves a viewer's email to an enriched securityContext (access.js
// buildSecurityContext output, including `groups`). Shared by checkAuth
// (REST/MCP) and checkSqlAuth (SQL API) so both auth paths populate the same
// shape. Cached per-email until next midnight ET.
async function resolveAccess(email) {
  if (!email) return access.buildSecurityContext(null, []);
  const cached = groupCache.get(email);
  if (cached && cached.expiresAt > Date.now()) return cached.ctx;

  // Local dev bypass: CUBE_GROUP_MAP supplies groups only. Gated on an explicit
  // CUBEJS_DEV_MODE=true so it fails closed wherever that is unset.
  if (process.env.CUBEJS_DEV_MODE === "true" && process.env.CUBE_GROUP_MAP) {
    const map = JSON.parse(process.env.CUBE_GROUP_MAP);
    const ctx = {
      ...access.buildSecurityContext(null, []),
      groups: map[email] ?? [],
    };
    groupCache.set(email, { ctx, expiresAt: nextMidnightEastern() });
    return ctx;
  }

  try {
    const { BigQuery } = require("@google-cloud/bigquery");
    // Cube's data driver is configured via CUBEJS_DB_BQ_* and runs jobs in
    // teamster-332318. This hand-rolled client inherits none of that: a bare
    // `new BigQuery()` defaults to the Cube Cloud host project (cubejs-cloud),
    // where this identity has no bigquery.jobs.create, so every identity read
    // throws, resolveAccess fails closed, and the whole network is denied.
    // Pin the project to the driver's own config.
    //
    // Credentials: a base64 key in CUBEJS_DB_BQ_CREDENTIALS when one is set.
    // Otherwise the client falls back to Application Default Credentials, which
    // covers both local dev and keyless deployments: with Cube Cloud OIDC
    // workload identity federation (GCP_POOL_AUDIENCE set), Cube writes a
    // credential file that the client library picks up as ADC. Keep the
    // projectId pin so ADC bills teamster-332318, not the ambient Cube Cloud
    // host project.
    const bqOptions = { projectId: process.env.CUBEJS_DB_BQ_PROJECT_ID };
    if (process.env.CUBEJS_DB_BQ_CREDENTIALS) {
      bqOptions.credentials = JSON.parse(
        Buffer.from(process.env.CUBEJS_DB_BQ_CREDENTIALS, "base64").toString(
          "utf8",
        ),
      );
    } else if (!process.env.GCP_POOL_AUDIENCE && !adcFallbackWarned) {
      // Neither a key nor keyless auth is configured, so identity reads run as
      // whatever ambient ADC there is. Locally that is the developer's own
      // login. On a deployment it is the Cube Cloud host principal, which lacks
      // bigquery.jobs.create and default-denies every viewer for a reason that
      // looks nothing like the cause. Say so once per process. This is a
      // diagnostic only: it gates nothing.
      //
      // Dev mode is deliberately NOT the discriminator. The documented local RLS
      // sign-off runs `CUBEJS_DEV_MODE=false npm run dev`, so refusing the
      // fallback outside dev mode would fail-close the exact workflow the
      // fallback exists for. There is no reliable Cube Cloud marker to gate on,
      // so warn rather than throw.
      adcFallbackWarned = true;
      console.warn(
        JSON.stringify({
          event: "cube_bq_credentials_fallback",
          message:
            "Neither CUBEJS_DB_BQ_CREDENTIALS nor GCP_POOL_AUDIENCE is set; identity reads are using ambient ADC. Expected locally. On a deployment, set GCP_POOL_AUDIENCE and GCP_SERVICE_ACCOUNT_EMAIL on THIS environment — branch environments do not inherit them.",
        }),
      );
    }
    const bq = new BigQuery(bqOptions);
    const universes = await loadUniverses(bq);
    const ctx = await identity.resolveIdentity(
      bq,
      email,
      universes,
      identity.PROD_ACCESS_DATASET,
    );
    groupCache.set(email, { ctx, expiresAt: nextMidnightEastern() });
    return ctx;
  } catch (err) {
    console.error(`resolveAccess failed for ${email}:`, err);
    return access.buildSecurityContext(null, []); // fail closed, stay available
  }
}

// Turns a jsonwebtoken failure into a message that names the failed check, so a
// 403 is diagnosable without server access. jsonwebtoken reports both the maxAge
// cap and the token's own `exp` as TokenExpiredError, distinguished only by the
// message text — hence the string check rather than a type check.
function jwtRejectionReason(err) {
  if (err?.name === "TokenExpiredError") {
    return String(err.message).includes("maxAge")
      ? "Token too old: exceeds the 12h maxAge cap measured from `iat`. Re-mint it: an API client should mint a fresh token per request; in the local Playground, clear `localhost` local storage or re-save the security context."
      : "Token expired: past its own `exp`.";
  }
  if (err?.name === "JsonWebTokenError") {
    // Covers a bad signature, a wrong/absent CUBEJS_API_SECRET on this
    // deployment, a missing `iat` under maxAge, and alg:none. Naming the secret
    // matters: an unset one on a branch environment is the likeliest cause and
    // is otherwise invisible.
    // One message is withheld. jsonwebtoken reports an UNSET secret as "secret
    // or public key must be provided" — that is deployment state, not a fact
    // about the caller's own token, and an unauthenticated caller learns from it
    // that this deployment has no signing secret at all. Every other message
    // here describes the token they minted, so it stays verbatim.
    const detail = String(err.message).startsWith("secret or public key")
      ? "the server could not verify it"
      : err.message;
    return `Invalid token: ${detail}. Check the signing secret matches this deployment's CUBEJS_API_SECRET, and that the token carries an \`iat\`.`;
  }
  return "Invalid token";
}

// Emulation moves PII visibility, so every emulated request leaves a trail in
// the deployment logs. Identities and a timestamp only — never row data.
function logEmulation(surface, caller, target) {
  console.log(
    JSON.stringify({
      event: "cube_emulation",
      surface,
      caller,
      target,
      at: new Date().toISOString(),
    }),
  );
}

module.exports = {
  driverFactory: () => ({
    type: "bigquery",
    database: "kipptaf_marts",
  }),

  contextToGroups: async ({ securityContext }) => {
    // Cube Cloud bypasses checkAuth and injects its own context, so
    // resolveAccess never runs on this path and every gated view default-denied
    // for console users (#4526). Enrich it here.
    //
    // CRITICAL: Cube Cloud MERGES a pasted Security Context into the TOP LEVEL
    // of this object. Every top-level value is therefore caller-supplied and
    // untrusted — including `groups` itself and the `region_key` /
    // `allowed_abbreviations` / `allowed_department_groups` values the
    // access_policy row_level filters interpolate. A console user pasting
    // `{"groups": ["staff-pii-all_in_scope"], "allowed_abbreviations": [...]}`
    // was previously honored verbatim, because the old one-line
    // `securityContext?.groups ?? []` read straight from that merged object.
    //
    // So this ALWAYS re-derives and OVERWRITES, never conditionally on whether
    // `groups` is already present. resolveAccess's output covers every key any
    // policy interpolates, so assigning it over the top neutralizes anything
    // pasted. Do not reintroduce a `!securityContext.groups` guard here — that
    // is exactly the bypass.
    //
    // Emulation: `cubeCloud.username` is the authenticated console user; a
    // pasted target arrives as top-level `email` (also mirrored at
    // `cubeCloud.userAttributes.email`). The same admin gate as the REST
    // `act_as` path applies, so a non-impersonator's pasted email is ignored and
    // they resolve as themselves.
    //
    // TRUST NOTE for code-owner review: `cubeCloud.username` is asserted by Cube
    // Cloud, not verified by our own `jwt.verify`. Before this change console
    // identity was not load-bearing for data access; now Cube Cloud's console
    // authentication establishes identity for RLS. Deliberate, and on par with
    // the trust the SQL API places in the connecting user.
    //
    // SECOND, SEPARATE ASSUMPTION, load-bearing and worth stating: a paste
    // cannot REPLACE the `cubeCloud` key itself. Cube Cloud must apply its own
    // block after the paste (`{...paste, cubeCloud: realBlock}`), or a console
    // user could paste `{"cubeCloud": {"username": "<anyone>"}}` and resolve that
    // person's real context — which would collapse this whole design, not just
    // the gate below. Tested on a Cube Cloud Dev Mode deployment: a
    // network-scoped caller pasting a school-scoped viewer's email as
    // `cubeCloud.username` still got their own four-region scope, so the injected
    // block wins — including against a FALSY paste. Pasting
    // `{"cubeCloud": null, "groups": ["student-region"], "region_key": "<a region>"}`
    // returned the caller's own four-region scope, not the single pasted region:
    // the gate still fired (so `cubeCloud: null` did not survive the merge) and
    // the pasted `groups` + `region_key` were both overwritten. That is the merge
    // order this gate needs, `{...paste, cubeCloud: realBlock}`, which makes the
    // pasted VALUE irrelevant.
    //
    // Empirical, not guaranteed: Cube Cloud's merge is closed-source and the OSS
    // tree carries no reference to `cubeCloud`, so re-confirm after a Cube Cloud
    // upgrade rather than treating it as settled.
    //
    // Determinism matters: Cube caches the selected policies under a hash of
    // this context computed BEFORE the hook runs
    // (`CompilerApi.hashRequestContext`), so the same input must always produce
    // the same output. Re-deriving unconditionally is deterministic — the
    // per-email cache in resolveAccess makes re-entry cheap.
    // Gate on the `cubeCloud` KEY, not on `cubeCloud.username`. A Cube Cloud
    // context whose username is absent must still be neutralized: falling
    // through to the `securityContext?.groups` return below would honor a pasted
    // `groups`, which is the exact bypass the overwrite exists to close. The
    // body needs no null handling for it — emulationInputsFromCubeCloud yields a
    // null caller, resolveEmulationTarget fails closed to a null target, and
    // resolveAccess(null) returns the empty default-deny context. So a missing
    // username denies cleanly instead of passing the paste through.
    if (securityContext?.cubeCloud) {
      const { caller, target, emulating } = access.resolveEmulationTarget({
        // Same shape as the REST branch above, via the surface adapter — the
        // caller/target extraction lives in access.js so both paths and their
        // unit tests exercise one implementation.
        ...access.emulationInputsFromCubeCloud(securityContext),
        impersonators: access.parseImpersonators(
          process.env.CUBE_IMPERSONATORS,
        ),
      });
      if (emulating) logEmulation("cubecloud", caller, target);
      Object.assign(securityContext, await resolveAccess(target));
    }
    return securityContext?.groups ?? [];
  },

  checkAuth: async (req, auth) => {
    // `auth` is the raw bearer token STRING (a custom checkAuth replaces Cube's
    // default JWT verify+decode). Verify the HS256 signature against
    // CUBEJS_API_SECRET ourselves, then resolve identity from the email claim.
    // An invalid/expired token → clean 403 (see catch below). No token at all
    // is a 401: resolving it to the empty default-deny context instead reached
    // the caller as a 500 "You requested hidden member" on every view, which
    // reads as an outage and tells the caller to edit the model.
    if (!auth) {
      throw new CubejsHandlerError(
        401,
        "Unauthorized",
        "No Authorization header. Send a signed token as `Authorization: <token>`.",
      );
    }
    let payload;
    try {
      // maxAge is a defense-in-depth cap independent of the token's own
      // `exp`: it derives from `iat` (issued-at) instead, so a compromised
      // or misconfigured minter can't extend a token's life by inflating
      // `exp` alone — jsonwebtoken rejects any token missing `iat` once
      // maxAge is set (fails closed). `mcp/server.py`'s `_mint_token` sets
      // both `iat` and a 5-minute `exp`, so this 12h ceiling is a backstop,
      // not the primary control.
      payload = jwt.verify(auth, process.env.CUBEJS_API_SECRET, {
        algorithms: ["HS256"],
        maxAge: "12h",
        // Absorb minor minter/server clock skew so a short-lived (5-min) token
        // isn't spuriously 403'd near its edges. Small relative to the token
        // life, and it fails closed — an expired token past the tolerance is
        // still rejected.
        clockTolerance: 30,
      });
    } catch (err) {
      // Mirror Cube's default checkAuth: a bad/expired token is a clean 403,
      // not a bare-Error 500 (only CubejsHandlerError carries a status).
      //
      // Say WHICH check failed. A single "Invalid token" for every failure is
      // what makes the maxAge cap a trap rather than a control: a Playground
      // token cached over 12h denies every view, and the symptom is
      // indistinguishable from a wrong secret or a missing one — so it reads as
      // an access-policy bug and costs an hour. The status stays 403 and the
      // control is unchanged; only the message differs. This leaks nothing
      // useful: a caller already knows their own token's age, and learning
      // "too old" versus "bad signature" does not help forge a signature.
      throw new CubejsHandlerError(
        403,
        "Forbidden",
        jwtRejectionReason(err),
        err,
      );
    }
    // Admin-gated emulation (#4526): an approved impersonator may pass an
    // `act_as` claim and get that target's real HR-derived context. For anyone
    // else `act_as` is ignored and they keep their own scope. The gate reads the
    // SIGNED `email` claim, so it is unforgeable. A future API-key branch
    // (#4501) slots in beside this one — it resolves a different context source,
    // not a different emulation rule.
    const { caller, target, emulating } = access.resolveEmulationTarget({
      ...access.emulationInputsFromToken(payload),
      impersonators: access.parseImpersonators(process.env.CUBE_IMPERSONATORS),
    });
    if (emulating) logEmulation("rest", caller, target);
    req.securityContext = await resolveAccess(target);
  },

  checkSqlAuth: async (req, user, password) => {
    const email =
      (process.env.CUBEJS_DEV_MODE === "true" &&
        process.env.CUBE_SQL_DEV_EMAIL) ||
      user;
    // Fail closed on an unset/blank SQL password: Cube validates the presented
    // password against the RETURNED one, so returning the env var unconditionally
    // would validate presented passwords against `undefined` when it is absent —
    // potentially accepting a blank-password connection. Return null to reject
    // every connection instead (Task 1 verdict: a null password rejects). The
    // REST path already fails closed here because jwt.verify throws on an absent
    // CUBEJS_API_SECRET.
    const sqlPassword = process.env.CUBEJS_SQL_PASSWORD;
    if (!sqlPassword) {
      console.error(
        "checkSqlAuth: CUBEJS_SQL_PASSWORD is not set — rejecting SQL API connection",
      );
      return {
        password: null,
        securityContext: access.buildSecurityContext(null, []),
      };
    }
    // Return the server-known SQL password (Cube's canonical checkSqlAuth
    // pattern). RLS identity is resolved from the connecting `user` (the email),
    // not from the presented password — which is absent on SET-USER re-auth
    // flows, so do not compare against it.
    return {
      password: sqlPassword,
      securityContext: await resolveAccess(email),
    };
  },

  // Domain allowlist and super-user gate: access.canSwitchSqlUser (#5517).
  canSwitchSqlUser: (current_user, new_user) =>
    access.canSwitchSqlUser(
      current_user,
      new_user,
      process.env.CUBEJS_SQL_SUPER_USER,
    ),
};
