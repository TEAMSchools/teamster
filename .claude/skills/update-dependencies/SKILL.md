---
name: update-dependencies
description:
  "Use when asked to update, upgrade, or bump the repo's dependencies, to run
  `update-dependencies.sh` or the VS Code dependency-update task, or to check a
  `chore/update-dependencies-<date>` branch for deprecated calls or for code a
  new release now makes redundant (uv.lock, dbt package-lock.yml, src/cube
  package.json, trunk), or to fold Dependabot's GitHub Actions or Docker PRs
  into one update PR."
---

# Update dependencies

`.vscode/scripts/update-dependencies.sh` upgrades uv, trunk, the Cube npm
packages, and each dbt project's packages in a new worktree, and leaves the
changes uncommitted. This skill commits them, finds what the bumps deprecate or
make redundant in our code, folds in Dependabot's GitHub Actions and Docker PRs,
and opens the PR. Mechanical fixes go on the same branch. For each larger one,
the user picks in-session: fix it now or file an issue.

## 1. Run the script

- Run it with `Bash(run_in_background=true)`:
  `cd /workspaces/teamster && bash .vscode/scripts/update-dependencies.sh`. It
  takes several minutes. Wait for the exit notification.
- `<wt>` below is the worktree's absolute path,
  `/workspaces/teamster/.claude/worktrees/<gh-user>/chore/update-dependencies-<YYYY-MM-DD>`.
  Every later command names `<wt>` explicitly (`git -C <wt>`, `<wt>/src/...`).
  Relying on the shell's working directory runs against `main` and reports a
  false clean.
- If `git -C <wt> status --porcelain` is empty, nothing changed. Report that,
  then remove the leftovers so tomorrow's run starts fresh:
  `git worktree remove <wt>` and `git branch -D <branch>`.
- If `dagster` moved in `uv.lock`, set the `dagster` git package's `revision:`
  in every `src/dbt/kipp*/packages.yml` to the new version and run `dbt deps` in
  each. The script cannot bump a git revision, and the macro must match
  dagster-dbt.
- Otherwise commit the bumps on their own, so later fixes stay separate:
  `git -C <wt> add -u && git -C <wt> commit -m "chore: update dependencies"`.

## 2. List what changed

- Python:
  `VIRTUAL_ENV= uv --directory <wt> run python <wt>/.claude/skills/update-dependencies/scripts/uv_lock_diff.py`
  (compares `HEAD~1` to disk; columns are bump kind, package, old, new).
- dbt packages: `git -C <wt> diff HEAD~1 -- 'src/dbt/*/package-lock.yml'`.
- Cube: `git -C <wt> diff HEAD~1 -- src/cube/package.json`.
- Trunk only bumps linters. It changes lint output, never our runtime code, so
  skip it here; step 7's Trunk CI check catches new findings.

## 3. Pick what to review

Review a bump when either holds:

- It is `major` or `minor`, and our code imports it. Check with
  `rg -l '^\s*(from|import) <module>' <wt>/src <wt>/tests <wt>/scripts` (module
  name can differ from the package: `google-cloud-bigquery` is
  `google.cloud.bigquery`).
- It is in the core set, at any bump size: `dagster*`, `dbt`, `dlt`, every dbt
  package, and every `@cubejs-backend/*` package. Dagster and dbt deprecate
  inside patch releases, and `dagster-*` libraries version as `0.x`, where a
  minor bump can break.

Skip the rest. A transitive package nobody imports cannot break our calls.

## 4. Check each picked bump

1. Read the release notes for every version from old to new, not only the
   newest. Sources: `mcp__github__list_releases` or the repo's `CHANGELOG.md`,
   then context7, then a web search. Note each item under Deprecated, Removed,
   Breaking, and Added or New.
2. Deprecated or removed: `rg` under `<wt>` for each named symbol, argument, or
   config key. Include `src/dbt/**/*.yml` and `dbt_project.yml` for dbt config
   keys.
3. Added: ask whether we hand-built the same thing. Likely homes:
   `src/teamster/core/utils/`, `src/teamster/libraries/`,
   `src/dbt/dbt_overrides/` macros (against `dbt_utils` or `dbt_external_tables`
   releases), and custom retry or pagination wrappers. A match needs the same
   behavior, not a similar name.
4. Confirm by running the code, since release notes miss things:
   - dbt:
     `uv run dbt parse --project-dir <wt>/src/dbt/kipptaf 2>&1 | rg -i deprecat`.
     Repeat for any project whose packages changed.
   - Dagster:
     `PYTHONWARNINGS=always VIRTUAL_ENV= uv --directory <wt> run pytest tests/test_dagster_definitions.py::test_definitions_all -s 2>&1 | rg -i 'deprecat|supersed|warning' | sort -u | head -40`.
     The test shells out to `dagster`, so `PYTHONWARNINGS` (inherited by the
     child) and `-s` (keeps its stderr) are both required; pytest's `-W` would
     show nothing. `always` also catches Dagster's own warning classes, such as
     `SupersessionWarning`, which a `DeprecationWarning` filter misses.

## 5. Act on findings

Sort each finding into one bucket:

| Bucket         | Test                                                                            | Action                                                                                                                                                       |
| -------------- | ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Mechanical fix | One-for-one rename, moved import, swapped argument; behavior unchanged          | Fix on the update branch, one commit per package: `refactor(<area>): replace deprecated <thing>`                                                             |
| Refactor       | Changes behavior, touches many files, or replaces our helper with the library's | Ask the user (below)                                                                                                                                         |
| Breaks now     | A removed API we still call, or a failing parse or test                         | Fix if mechanical. Otherwise ask the user (below); pinning below the breaking version in `pyproject.toml` or `packages.yml` and re-locking is a third option |

For each refactor, ask with `AskUserQuestion`, one question per finding, before
opening the PR. The question names the package and version, what our code does
now, what the release offers, and which files would change. Options:

- Fix now: make the change on the update branch, as its own commit.
- File an issue: open one from `.github/ISSUE_TEMPLATE/feature_request.md` per
  the root CLAUDE.md issue rules, and add `Refs #N` to the PR body.

Before each fix, read the nearest CLAUDE.md for the touched path. Verify with
the root CLAUDE.md suite rule (`uv run pytest <touched tests>`,
`uv run dbt build --select <model>+`).

## 6. Fold in Dependabot's Actions and Docker PRs

The script does not touch workflow `uses:` pins or the `Dockerfile` base image.
Dependabot opens those as separate PRs. Carry them on this branch so one PR
lands every bump.

1. List them with `mcp__github__search_pull_requests`, query
   `is:open author:app/dependabot`, owner `TEAMSchools`, repo `teamster`.
   `gh pr list` is denied. Read each PR's head branch with
   `mcp__github__pull_request_read`, method `get` (`head.ref`); the root
   CLAUDE.md `gh api` allowlist does not cover it. Keep the PRs whose head
   branch starts with `dependabot/github_actions/` or `dependabot/docker/`.
2. `git -C <wt> fetch origin <head-branch-1> <head-branch-2> ...`, naming every
   kept branch.
3. For each, in `<wt>`:
   `s=$(git rev-parse origin/<head-branch>); git cherry-pick -n "$s" && git commit -C "$s" --reset-author`.
   A plain `git cherry-pick` keeps Dependabot as the author, and commit signing
   then fails with `403 | Author is invalid`. `-C` keeps Dependabot's message.
   On a conflict, the commit does not run: keep the newer version in each
   conflicted file, then
   `git -C <wt> add -u && git -C <wt> commit -C "$s" --reset-author`.
4. Do not review release notes for these. CI exercises every workflow and builds
   the image on this PR.
5. In the PR body, write `Supersedes #N` for each folded PR. Also list each open
   Dependabot `uv` or `npm` PR whose version this branch already meets or
   passes. After merge, close any of them Dependabot leaves open.

## 7. Push and open the PR

1. `git -C <wt> push -u origin <branch>`. A pre-push trunk failure is usually a
   linter that trunk just upgraded: fix the finding, commit, push again.
2. Open the PR with `mcp__github__create_pull_request` from
   `.github/pull_request_template.md`. In Summary, list the notable bumps, each
   fix, and the folded Dependabot PRs. In Reviewer Notes, list each filed issue
   with its `Refs #N`. When nothing turned up, say which packages you checked.
3. Then follow the root CLAUDE.md _Pull requests and CI_ steps for CI and
   `claude-review`.

## Common mistakes

- Reading only the newest release's notes. A skipped middle version often holds
  the deprecation.
- Treating a matching name as a match. The library's version may differ on
  nulls, retries, or timezones; that is a decision, not a mechanical fix.
- Grepping only `src/teamster`. dbt config keys live in YAML, and `scripts/` and
  `tests/` import libraries too.
