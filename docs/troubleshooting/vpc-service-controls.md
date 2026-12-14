# Troubleshooting VPC Service Controls

A VPC Service Controls perimeter named `teamster_data` surrounds the
`teamster-332318` project. It covers BigQuery, Cloud Storage and Artifact
Registry. A request from outside the perimeter is refused unless an allow rule
matches it, even when the caller's IAM permissions are correct.

The rules live in `.gcloud/vpc-sc/`. Each rule names who may come in, from which
network, and to which services.

!!! note "Dry-run mode"

    While the perimeter is in dry-run mode, nothing is refused. A request that
    the perimeter would refuse is only logged. The errors below appear once the
    perimeter is enforced.

## Recognize a perimeter denial

A perimeter denial looks like an IAM error, but the fix is different. Look for
these signs:

- The status is `403` or `PERMISSION_DENIED`.
- The message contains `Request is prohibited by organization's policy`.
- The message ends with `vpcServiceControlsUniqueIdentifier:` and a long id.
- The error details name `VPC_SERVICE_CONTROLS` or `SECURITY_POLICY_VIOLATED`.

An IAM error instead says the caller lacks a named permission, such as
`bigquery.jobs.create`. Granting a role does not fix a perimeter denial.

## Find the violation

Copy the id after `vpcServiceControlsUniqueIdentifier:`. In
[Logs Explorer](https://console.cloud.google.com/logs/query?project=teamster-332318),
run this query, with the id in place of `<id>`:

```text
log_id("cloudaudit.googleapis.com/policy")
protoPayload.metadata.vpcServiceControlsUniqueId="<id>"
```

Read these fields in the matching entry:

| Field                                            | What it tells you            |
| ------------------------------------------------ | ---------------------------- |
| `protoPayload.authenticationInfo.principalEmail` | Who made the request         |
| `protoPayload.requestMetadata.callerIp`          | Where the request came from  |
| `protoPayload.serviceName`                       | Which service it called      |
| `protoPayload.metadata.violationReason`          | Why no rule matched          |
| `protoPayload.metadata.dryRun`                   | `true` if it was only logged |

Common reasons:

- `NO_MATCHING_ACCESS_LEVEL`: no rule allows this caller from this network.
- `NETWORK_NOT_IN_SAME_SERVICE_PERIMETER`: the caller runs on Google's network
  but outside the perimeter. Cube Cloud, AppSheet and the claude.ai connector
  look like this.
- `RESOURCES_NOT_IN_SAME_SERVICE_PERIMETER`: a caller inside the perimeter
  reached a resource outside it. This needs an egress rule, not an ingress rule.

## Fix it

1. Decide whether the caller should get in. If not, the perimeter is working.
2. Add or change a rule in `.gcloud/vpc-sc/ingress.yaml` (callers coming in) or
   `egress.yaml` (calls going out). Keep every existing rule: applying the file
   replaces the whole list.
3. Open a pull request with the change.
4. A person with Access Context Manager rights runs
   `bash .gcloud/vpc-sc/apply.sh`. The script changes only the perimeter's
   dry-run settings.
5. Once the perimeter is enforced, the change does nothing until it is promoted.
   Check that the dry-run logs show no new violations, then run
   `gcloud access-context-manager perimeters dry-run enforce teamster_data --policy=879547694886`.
6. Repeat the request. A rule change can take a minute to reach every service.

---

**See also:** [Troubleshooting Dagster](dagster.md) ·
[Troubleshooting dbt](dbt.md) · [Codespaces](../guides/codespaces.md)
