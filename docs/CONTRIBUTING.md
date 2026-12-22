# Contributing

Read our [Code of Conduct](CODE_OF_CONDUCT.md) to keep our community
approachable and respectful.

## Make Changes

Create a branch, make your changes, and commit them. See
[GitHub flow](https://docs.github.com/en/get-started/quickstart/github-flow) for
the basics.

When you're ready, open a
[pull request](https://docs.github.com/en/pull-requests) against `main` and fill
in the PR template.

## Code Review

Once a PR is opened, the `asana-sync` workflow creates a task for it in our
[Teamster Asana project](https://app.asana.com/0/1205971774138578/1205971926225838).

- [ ] Find yours by **title** or **number**
- [ ] Set the **due date** and **assignee**
- [ ] Make sure you are a **follower** on the task

GitHub automatically assigns default reviewers based on the files changed:

| Filepath                            | Default approvers                                                                    |
| ----------------------------------- | ------------------------------------------------------------------------------------ |
| `src/dbt/kipptaf/models/extracts/`  | [Analytics Engineers](https://github.com/orgs/TEAMSchools/teams/analytics-engineers) |
| `src/dbt/kipptaf/models/marts/`     | [Analytics Engineers](https://github.com/orgs/TEAMSchools/teams/analytics-engineers) |
| `src/dbt/kipptaf/models/metrics/`   | [Analytics Engineers](https://github.com/orgs/TEAMSchools/teams/analytics-engineers) |
| `src/dbt/kipptaf/models/exposures/` | [Analytics Engineers](https://github.com/orgs/TEAMSchools/teams/analytics-engineers) |
| `src/teamster/`                     | [Data Engineers](https://github.com/orgs/TEAMSchools/teams/data-engineers)           |
| `docs/`                             | [Data Team](https://github.com/orgs/TEAMSchools/teams/data-team)                     |
| `.claude/skills/`                   | [Data Team](https://github.com/orgs/TEAMSchools/teams/data-team)                     |
| `.claude/skills/` scripts and SQL   | [Platform](https://github.com/orgs/TEAMSchools/teams/platform)                       |
| All other directories               | [Admins](https://github.com/orgs/TEAMSchools/teams/admins)                           |

### Automated checks

Several checks run automatically on every non-draft PR:

**Trunk** — lints Python and SQL. Note: Pyright is excluded from the CI check;
run `trunk check` locally to catch type errors before pushing. Fix any failures
with `trunk check` and `trunk fmt`.

**dbt Cloud** — builds modified dbt models in a branch dataset on BigQuery. If
it fails, click **Details** on the failing check, expand **Invoke
`dbt build ...`**, and select **Debug Logs**.

**Dagster Cloud** — builds Docker images for any affected code locations and
creates a branch deployment. Triggered only when relevant source paths change.
Skipped on draft PRs.

**Claude Code Review** — posts an automated code review comment when the PR is
opened or marked ready for review. Review the comment and address valid
feedback; dismiss false positives with a brief reply explaining why. A finding
that cites a rule in a `.claude/rules/` file is fixed or left open for the
rule's owner, never dismissed; use your judgement on the rest. You can also tag
**Claude** in a PR comment to ask it to investigate a CI failure or answer
questions about the change.

### Merge conflicts

If your branch has conflicts with `main`, see
[Resolving a merge conflict](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/addressing-merge-conflicts/resolving-a-merge-conflict-using-the-command-line).

As you address review feedback, mark each conversation as
[resolved](https://docs.github.com/en/github/collaborating-with-pull-requests/commenting-on-a-pull-request#resolving-conversations).

## Reverting a merged commit

If a merged PR introduced a regression, revert via git rather than manually
editing files:

```bash
git revert <commit-sha>  # SHA is on the PR page or in git log
```

This creates a new revert commit that undoes the change while preserving
history. Open a PR with the revert commit as you would any other change.

## After Merge

Once your PR merges to `main`, GitHub Actions rebuilds Docker images for any
affected code locations and deploys them to Dagster Cloud production. Your
changes are live once the deploy workflow completes.
