#!/bin/bash
# False-positive corpus for check-output.sh detection (Batch 6, #16-19/#29/#30).
# Every case here is a BENIGN tool output that must NOT be flagged as a secret.
# This is the back-out gauge: any new detection rule that trips one of these is
# too broad and must be tuned or dropped. Keep these realistic.
#
# Usage: bash tests/hooks/test_fp_corpus.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tests/hooks/helpers.sh
source "${SCRIPT_DIR}/helpers.sh"

echo ""
echo "========================================="
echo " FP corpus — benign output must stay clean"
echo "========================================="

echo ""
echo -e "${YELLOW}Code / logs / structured output${NC}"
check_output "git log line" clean "abc1234 feat(x): add retry to loader"
check_output "python code" clean "def hello():
    return {'status': 'ok', 'count': 42}"
check_output "json api response" clean '{"id": 4291, "name": "Newark Lab", "status": "active", "enrollment": 612}'
check_output "dbt run line" clean "1 of 5 OK created sql table model analytics.fct_attendance [SELECT in 2.3s]"
check_output "dagster run id (uuid)" clean "Run 7f3a9c2e-1b4d-4e8a-9c2f-0a1b2c3d4e5f STARTED for asset kipptaf/marts/fct_x"
check_output "config snippet" clean "timeout: 30
retries: 3
log_level: info"
check_output "url with query params" clean "GET https://api.example.com/v1/users?page=2&limit=50&sort=name"
check_output "ls -l output" clean "drwxr-xr-x 5 vscode vscode 4096 Jun  3 10:00 src"

echo ""
echo -e "${YELLOW}Long / high-entropy-looking but benign (#29 risk)${NC}"
check_output "sha256 checksum (64 hex)" clean "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
check_output "sha512 checksum (128 hex)" clean "cf83e1357eefb8bdf1542850d66d8007d620e4050b5715dc83f4a921d36ce9ce47d0d13c5d85f2b0ff8318d2877eec2f63b931bd47417a81a538327af927da3e"
check_output "git commit sha (40 hex)" clean "commit 9b1246a89c0ffee1234567890abcdef12345678"
check_output "data-uri png image (long base64)" clean "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
check_output "uuid list" clean "7f3a9c2e-1b4d-4e8a-9c2f-0a1b2c3d4e5f 1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d"
check_output "base64 of benign prose" clean "VGhlIHF1aWNrIGJyb3duIGZveCBqdW1wcyBvdmVyIHRoZSBsYXp5IGRvZyBhbmQgcnVucyBhd2F5"

echo ""
echo -e "${YELLOW}Prose mentioning secret-ish words (#19 generic risk)${NC}"
check_output "prose: set the api key" clean "Set the api_key in your config file before running the loader."
check_output "prose: token expires" clean "The session token expires after 60 minutes; refresh as needed."
check_output "prose: password reset" clean "Click the link to reset your password if you forgot it."
check_output "yaml key with short value" clean "api_key: changeme
log_level: debug"
# documentation placeholders with a 16+ char value (review #3 boundary case)
check_output "doc placeholder: password" clean "password: enter-your-password-here"
check_output "doc placeholder: api_key caps" clean "api_key: YOUR_API_KEY_GOES_HERE"
check_output "doc placeholder: example token" clean "access_token: replace-with-your-token"
check_output "env-var name mention" clean "Set GITHUB_TOKEN in CI; the secret is injected at deploy time."

echo ""
echo -e "${YELLOW}dbt / BigQuery / GitHub identifiers (2026-09 false positives)${NC}"
# The 120-char heuristic fired on dot-free paths and identifier runs; every
# case here is a real tool-output shape that must stay clean.
hex32=0123456789abcdef0123456789abcdef
hex40=9b1246a89c0ffee1234567890abcdef12345678
check_output "dbt compiled test path (120 chars, dot-free)" clean "compiled code at target/compiled/kipptaf/models/powerschool/staging/tests/dbt_utils_unique_combination_o_${hex32}.sql"
check_output "ls error with absolute compiled path" clean "ls: cannot access '/workspaces/teamster/target/compiled/kipptaf/models/powerschool/staging/tests/dbt_utils_unique_combination_o_${hex32}': No such file or directory"
check_output "dbt test node id (32-hex hash)" clean "test.kipptaf.dbt_utils_unique_combination_o_${hex32}"
check_output "dbt Cloud CI dataset name" clean "dbt_cloud_pr_70403104388001_5241_students"
check_output "BigQuery anonymous dataset (40 hex)" clean "_${hex40}"
check_output "hex ids joined by underscores (150 chars)" clean "_${hex40}/anon${hex40}_${hex32}_${hex32}"
check_output "dbt Cloud run JSON (ids + git_sha)" clean mcp__dbt__get_job_run_details "{\"id\": 70403224236955, \"trigger_id\": 70403224236900, \"account_id\": 70403103922126, \"environment_id\": 70403104388001, \"job_definition_id\": 70403104388009, \"status\": 20, \"git_sha\": \"${hex40}\", \"href\": \"https://cloud.getdbt.com/deploy/70403103922126/projects/70403103925177/runs/70403224236955/\"}"
check_output "dbt log invocation_id + node ids" clean "23:14:02  invocation_id: 7f3a9c2e-1b4d-4e8a-9c2f-0a1b2c3d4e5f
23:14:09  2 of 812 START test dbt_utils_unique_combination_o_${hex32}  [RUN]
23:14:12    compiled code at target/compiled/kipptaf/models/powerschool/staging/tests/dbt_utils_unique_combination_o_${hex32}.sql"
check_output "markdown rule of 130 dashes" clean "$(printf -- '-%.0s' {1..130})"

# dagster-dbt names an asset check after the full dbt test name, which embeds
# the model's Title_Case column names: a dot-free, mixed-case run of 135-290
# chars with an underscore every few letters (2026-09-22, get_run_logs).
mdl="stg_amplify__mclass__sftp__pm_student_summary"
cols="Student_Primary_ID__School_Year__Benchmark_Period__Assessment_Measure__Assessment_Grade"
check_output "dagster asset check planned event (dbt test name)" clean \
	"__ASSET_JOB intends to execute asset check dbt_utils_unique_combination_of_columns_${mdl}_${cols} on asset [\"kippnewark\", \"amplify\", \"${mdl}\"]"
check_output "dbt accepted_values test name with short upper codes" clean \
	"asset check accepted_values_${mdl}__Benchmark_Period__BOY__MOY__EOY__PM1__PM2__PM3__PM4__PM5__PM6"

# A GitHub blob URL is one run from past `github.com` to `.md`: 129-169 chars
# for claude-* spec branches, mixed case from the org name, no underscores
# (2026-09-22, issue_read get_comments on #5381).
check_output "GitHub blob URL for a spec branch" clean mcp__github__issue_read \
	"Spec: https://github.com/TEAMSchools/teamster/blob/cbini/fix/claude-attendance-interventions-snapshot-fanout/docs/superpowers/specs/2026-09-17-attendance-interventions-snapshot-fanout-design.md"

# dbt Cloud get_job_run_details: artifact_s3_path and run_steps[].log_path are
# Hive-partitioned S3 object keys whose opaque account id defeats the separator
# test. Synthetic ids, built from parts so this source holds no 120-char run.
s3_acct="account=act_2Xk9QpLmN4vRt7YbWc3HsJdFgZa/project=211862/env=70403104014899"
s3_run="run=0f3a9c2e-7b1d-4e8a-9c6f-2d5b8e1a7c40"
check_output "dbt Cloud run artifact and step log S3 keys" clean mcp__dbt__get_job_run_details \
	"{\"artifact_s3_path\": \"prod-us-c1/dbtcloudruns/run-artifacts/v1/${s3_acct}/user=serviceaccts/date=2026-12-09/${s3_run}/artifacts/target\", \"log_path\": \"prod-us-c1/dbtcloudruns/stdout/run_step/v1/${s3_acct}/date=2026-12-09/${s3_run}/run_step=7e21b4c9-3a5f-4d08-b6e2-91c4f0a8d357/logs.txt\"}"

# A VPC Service Controls policy audit entry carries a troubleshoot token far
# past 120 chars. Synthetic values, built from parts so this source holds no
# 120-char run.
vpcsc_seg="eSB71wNbWgDmA7yW90UC76pUY-jlWf5CBjuSwWyq"
vpcsc_tok="${vpcsc_seg}${vpcsc_seg}${vpcsc_seg}${vpcsc_seg}${vpcsc_seg}${vpcsc_seg}"
vpcsc_uid="${vpcsc_seg}Xr4kPq9TzLm2${vpcsc_seg}"
check_output "VPC-SC policy audit entry (compact JSON)" clean mcp__gcp-observability__list_log_entries \
	"{\"metadata\":{\"@type\":\"type.googleapis.com/google.cloud.audit.VpcServiceControlAuditMetadata\",\"vpcServiceControlsUniqueId\":\"${vpcsc_uid}\",\"violationReason\":\"NO_MATCHING_ACCESS_LEVEL\",\"vpcServiceControlsTroubleshootToken\":\"${vpcsc_tok}\"},\"authenticationInfo\":{\"oauthInfo\":{\"oauthClientId\":\"104729384756102938475\"}}}"
check_output "VPC-SC troubleshootToken (pretty-printed)" clean mcp__gcp-observability__list_log_entries \
	"{
  \"troubleshootToken\": \"${vpcsc_tok}\"
}"

# A 1Password reference names a vault; the bare scheme, or a template whose
# vault is a placeholder, names nothing (tests/conftest.py, tests/CLAUDE.md).
scheme="op:""//"
check_output "1Password ref template in code" clean Read \
	"        [\"op\", \"read\", f\"${scheme}{vault}/{item}/{filename}\"],"
check_output "1Password scheme named in prose" clean Read \
	"fixtures (\`${scheme}\`, key headers, cloud tokens) get redacted"

# Asana PAT rule (\b[12]/<digits>(/<digits>)?:<32 hex>): gid-bearing Asana
# URLs, ratios, and hex digests after a colon are not PATs.
check_output "Asana task URL with gids" clean mcp__asana__get_task \
	"https://app.asana.com/0/1200000000000001/1200000000000002"
check_output "ratio then a git sha" clean "merged 1/2 files; head at 0123456789abcdef0123456789abcdef01234567"
check_output "md5 digest after a key" clean "md5:0123456789abcdef0123456789abcdef"

# A Cloud Logging long-running-operation name is one run of 120+ chars, mixed
# case from collection names (workloadIdentityPools), with segments over 15 chars.
gcp_op="projects/123456789012/locations/global/workloadIdentityPools/cube-pool/providers/cube-cloud/operations/bigarkmm4lmameeyrotioaq000000000"
check_output "GCP workload identity provider operation name" clean mcp__gcp-observability__list_log_entries \
	"{\"response\": {\"name\": \"${gcp_op}\"}}"
check_output "GCP operation name after an API host" clean mcp__gcp-observability__list_log_entries \
	"https://iam.googleapis.com/v1/${gcp_op}"

# A Dagster multi-partition cursor is base64 of {"last_seen_key": {...}} (dagster
# MultiPartitionCursor), 132 chars for these two dimensions.
dagster_cursor=$(printf '{"last_seen_key": {"grade_level_subject": "Grade3FASTELAReading", "school_year_term": "SY27/PM2"}}' | base64 -w0)
check_output "Dagster multi-partition cursor" clean mcp__dagster-plus__list_asset_partition_keys \
	"{\"partition_keys\": [\"Grade3FASTELAReading|SY27/PM1\", \"Grade3FASTELAReading|SY27/PM2\"], \"cursor\": \"${dagster_cursor}\", \"has_more\": true}"
# GCS partition paths from get_partition_key_path, as reencode_avro_partitions.py prints them.
check_output "Dagster GCS partition path" clean \
	"WOULD RE-ENCODE: dagster/kippmiami/fldoe/fast/_dagster_partition_grade_level_subject=Grade3FASTELAReading/_dagster_partition_school_year_term=SY27/PM2/data"

print_summary "FP corpus"
