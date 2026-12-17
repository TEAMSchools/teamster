#!/bin/bash
# Tests for PostToolUse output scanner (check-output.sh):
# secret patterns, token detection, connection strings, high-entropy heuristic.
#
# Usage: bash tests/hooks/test_output_scanner.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=tests/hooks/helpers.sh
source "${SCRIPT_DIR}/helpers.sh"

echo ""
echo "========================================="
echo " Output Scanner (check-output.sh)"
echo "========================================="

if [[ ! -f ${OUTPUT_HOOK} ]]; then
	echo -e "  ${YELLOW}SKIP${NC}: ${OUTPUT_HOOK} not found"
	exit 0
fi

# ─── Secret pattern detection ────────────────────────────────────────────────
echo ""
echo -e "${YELLOW}PostToolUse: Secret pattern detection${NC}"

check_output "op:// reference in output" deny "op://vault/item/field"
# synthetic test fixture, not a real key
# trunk-ignore(gitleaks/private-key)
check_output "private key header" deny "-----BEGIN RSA PRIVATE KEY-----"
check_output "EC private key" deny "-----BEGIN EC PRIVATE KEY-----"
check_output "OPENSSH private key" deny "-----BEGIN OPENSSH PRIVATE KEY-----"
# synthetic test fixture, not a real key
# trunk-ignore(gitleaks/gcp-api-key)
check_output "Google API key pattern" deny "AIzaSyA1234567890abcdefghijklmnopqrstuv"
check_output "Google OAuth token" deny "ya29.a0AfH6SMBx-example-token-value"
check_output "goog_ prefixed secret" deny "goog_AbCdEfGhIjKlMnOpQr"
check_output "normal command output" clean "total 42\ndrwxr-xr-x 5 user user 4096 Mar 19 10:00 src"
check_output "git log output" clean "abc1234 feat: add new feature"
check_output "Python traceback" clean "Traceback (most recent call last):\n  File \"main.py\""
check_output "JWT token" deny "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0"
check_output "AWS access key" deny "AKIAIOSFODNN7EXAMPLE"
check_output "DB connection string" deny "postgres://admin:s3cret@db.example.com:5432/prod"
check_output "service account JSON" deny '{"type": "service_account", "project_id": "test"}'
check_output "GitHub PAT" deny "ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmn"
check_output "GitHub fine-grained PAT" deny "github_pat_11AAAAAA0aaaaaaaaaaaaa_BBBBBBBBBBBBBBBBbbbbbbbbbbbbbbbbbbbb0000000000000000000"
check_output "GitHub server token (ghs_)" deny "ghs_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmn"
check_output "GitHub user-to-server (ghu_)" deny "ghu_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmn"
check_output "GitHub OAuth token (gho_)" deny "gho_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmn"
check_output "GitHub refresh token (ghr_)" deny "ghr_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmn"
# 1Password service-account token: ops_ + base64url JWT-style payload.
check_output "1Password service-account token" deny "ops_eyJzaWduSW5BZGRyZXNzIjoiZXhhbXBsZS4xcGFzc3dvcmQuY29tIiwidXNlckF1dGgiOnsibWV0aG9kIjoiU1JQZy00MDk2In0sImVtYWlsIjoiZmFrZUBleGFtcGxlLmNvbSJ9"
check_output "ops_ prefix without JWT shape" clean "ops_short"
check_output "PostgreSQL (ql) conn string" deny "postgresql://admin:s3cret@db.example.com:5432/prod"
check_output "MongoDB+SRV conn string" deny "mongodb+srv://admin:s3cret@cluster.example.com/prod"
check_output "MySQL connection string" deny "mysql://admin:s3cret@db.example.com:3306/prod"
check_output "normal base64 (not JWT)" clean "eyJqdXN0IjoiZGF0YSJ9"

# ─── Tool-specific scanning ──────────────────────────────────────────────────
echo ""
echo -e "${YELLOW}PostToolUse: Tool-specific scanning${NC}"

check_output "WebFetch with op://" deny WebFetch "config: op://vault/item/field"
# synthetic test fixture, not a real key
# trunk-ignore(gitleaks/private-key)
check_output "WebSearch with private key" deny WebSearch "-----BEGIN RSA PRIVATE KEY-----"
check_output "WebFetch normal content" clean WebFetch "<html><body>Hello</body></html>"
check_output "Read with op:// in content" deny Read "config: op://vault/item/field"
check_output "Grep with private key match" deny Grep "-----BEGIN RSA PRIVATE KEY-----"
check_output "Read normal file content" clean Read "def hello():\n    return 42"
check_output "Grep normal match" clean Grep "import dagster"
# #31: Glob output is now scanned too (narrow — Glob returns paths, but a path
# could carry a token-shaped string)
check_output "Glob result with op:// (gate includes glob)" deny Glob "/repo/op://vault/item/field"
check_output "Glob normal paths" clean Glob "/src/a.py\n/src/b.py"

# ─── MCP tool output scanning ────────────────────────────────────────────────
echo ""
echo -e "${YELLOW}PostToolUse: MCP tool output scanning${NC}"

check_output "MCP tool with op://" deny "mcp__claude_ai_Google_Cloud_BigQuery__execute_sql_readonly" "op://vault/item/field"
check_output "MCP tool with private key" deny "mcp__dagster__get_run" "-----BEGIN RSA PRIVATE KEY-----"
check_output "MCP tool clean output" clean "mcp__claude_ai_Google_Cloud_BigQuery__execute_sql_readonly" "rows_affected: 42"

# ─── High-entropy string boundary (120 chars) ────────────────────────────────
echo ""
echo -e "${YELLOW}PostToolUse: High-entropy string boundary (120 chars)${NC}"

# Mixed-case fixture: the heuristic skips single-case runs (identifiers/paths).
str_120=$(printf 'gG%.0s' {1..60})
str_119="${str_120:1}"
str_121="${str_120}g"
check_output "119-char string (under threshold)" clean "${str_119}"
check_output "120-char string (at threshold)" deny "${str_120}"
check_output "121-char string (over threshold)" deny "${str_121}"
# Deterministic mixed-case base64 blob (~200 chars) — the real target shape.
b64_blob=$(printf 'The quick brown fox jumps over the lazy dog 0123456789 %.0s' {1..3} | base64 -w0)
check_output "mixed-case base64 blob over threshold" deny "blob ${b64_blob}"
check_output "120 lowercase-only run is not a blob" clean "$(printf 'g%.0s' {1..120})"
check_output "120 uppercase-only run is not a blob" clean "$(printf 'G%.0s' {1..120})"
# The heuristic replaces only the flagged run, so siblings survive. Named
# patterns, and a run found only after decoding, still redact every string.
pem_body=$(printf 'fake DER 0123456789 abcdefghij KLMNOPQRST %.0s' {1..12} | base64 -w64)
ca_b64=$(printf -- '-----BEGIN CERTIFICATE-----\n%s\n-----END CERTIFICATE-----\n' "${pem_body}" | base64 -w0)
key_b64=$(printf -- '-----BEGIN PRIV''ATE KEY''-----\n%s\n' "${pem_body}" | base64 -w0)
decode_only=$(printf 'inner %s' "${str_120}" | base64 -w0)
gke_out() { jq -n --arg c "$1" '{tool_name: "mcp__gke__get_cluster", tool_response: [{type: "text", text: ({endpoint: "34.0.0.1", currentMasterVersion: "1.33.5-gke.1000000", masterAuth: {clusterCaCertificate: $c}} | tojson)}]}'; }
gke_ca=$(gke_out "${ca_b64}")
gke_key=$(gke_out "${key_b64}")
gke_decode=$(gke_out "${decode_only}")
bash_blob=$(jq -n --arg c "endpoint 34.0.0.1 blob ${b64_blob}" '{tool_name: "Bash", tool_response: {stdout: $c, stderr: ""}}')
expect_redacted_sibling "GKE cluster CA cert: only the cert is replaced" \
	"${gke_ca}" "${ca_b64}" "1.33.5-gke.1000000" kept
expect_redacted_sibling "Bash stdout blob: surrounding text kept" \
	"${bash_blob}" "${b64_blob}" "endpoint 34.0.0.1" kept
expect_redacted_sibling "base64 private key in GKE output: whole result redacted" \
	"${gke_key}" "${key_b64}" "1.33.5-gke.1000000" gone
expect_redacted_sibling "run found only after decoding: whole result redacted" \
	"${gke_decode}" "${decode_only}" "1.33.5-gke.1000000" gone
# A flagged prefix printed before the full blob must not split it and leave the tail.
bash_prefix=$(jq -n --arg c "preview ${b64_blob:0:150}... full ${b64_blob}" '{tool_name: "Bash", tool_response: {stdout: $c, stderr: ""}}')
bare_string=$(jq -n --arg c "endpoint 34.0.0.1 blob ${b64_blob}" '{tool_name: "mcp__gke__get_cluster", tool_response: $c}')
expect_redacted_sibling "flagged prefix before its full blob: tail not left behind" \
	"${bash_prefix}" "${b64_blob:150}" "preview" kept
expect_redacted_sibling "bare-string tool_response: only the blob is replaced" \
	"${bare_string}" "${b64_blob}" "endpoint 34.0.0.1" kept
# The Dagster cursor and partition-path exemptions (test_fp_corpus.sh) are
# shape-bound: base64 JSON that is not exactly a cursor, a cursor with an extra
# key or an over-long value, a cursor glued to a blob, and an over-long partition
# key still trip.
not_cursor=$(printf '{"last_seen": {"grade_level_subject": "Grade3FASTELAReading", "school_year_term": "SY27/PM2"}}' | base64 -w0)
check_output "base64 JSON without last_seen_key is not a cursor" deny "{\"cursor\": \"${not_cursor}\"}"
extra_key=$(printf '{"last_seen_key": {"grade_level_subject": "Grade3FASTELAReading", "school_year_term": "SY27/PM2"}, "x": "1"}' | base64 -w0)
check_output "cursor JSON with an extra key" deny "{\"cursor\": \"${extra_key}\"}"
long_val=$(printf '{"last_seen_key": {"d": "%s"}}' "$(printf 'gG%.0s' {1..40})" | base64 -w0)
check_output "cursor JSON with an 80-char key value" deny "{\"cursor\": \"${long_val}\"}"
# base64 -d prints what it decoded before a non-alphabet char, so a valid cursor
# glued to a blob with - _ or a mid-run = must not pass as a cursor.
cursor=$(printf '{"last_seen_key": {"grade_level_subject": "Grade3FASTELAReading", "school_year_term": "SY27/PM2"}}' | base64 -w0)
for sep in - _ =; do
	check_output "cursor glued to a blob with '${sep}'" deny "{\"cursor\": \"${cursor}${sep}${str_120}\"}"
done
check_output "partition path with a 120-char key" deny \
	"dagster/kippmiami/fldoe/fast/_dagster_partition_grade_level_subject=${str_120}/data"

echo ""
echo -e "${YELLOW}PostToolUse: Non-scanned tools${NC}"

check_output "Write tool output not scanned" clean Write "op://vault/item/field"
check_output "Edit tool output not scanned" clean Edit "op://vault/item/field"

# ─── Exit code regression: hooks must exit 0, not 1 ──────────────────────────
# Claude Code treats exit 1 as a non-blocking error (output still shown).
# Only exit 0 with deny JSON on stdout is honored as a block.
echo ""
echo -e "${YELLOW}PostToolUse: Exit code regression (must exit 0 on deny)${NC}"

# trunk-ignore-begin(shellcheck/SC2312): command substitution in function args is intentional
expect_deny_exit0 "PostToolUse JWT deny exits 0" "${OUTPUT_HOOK}" \
	"$(jq -n --arg c 'eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0' \
		'{tool_name: "Read", tool_response: {content: $c, stdout: $c, stderr: ""}}')"
expect_deny_exit0 "PostToolUse op:// deny exits 0" "${OUTPUT_HOOK}" \
	"$(jq -n --arg c 'config: op://vault/item/field' \
		'{tool_name: "Bash", tool_response: {content: $c, stdout: $c, stderr: ""}}')"
expect_deny_exit0 "PostToolUse high-entropy deny exits 0" "${OUTPUT_HOOK}" \
	"$(jq -n --arg c "$(printf 'gG%.0s' {1..60})" \
		'{tool_name: "Bash", tool_response: {content: $c, stdout: $c, stderr: ""}}')"
# trunk-ignore-end(shellcheck/SC2312)

# ─── Schema regression: hook must read .tool_response (Claude Code's payload key) ──
# Earlier the hook read .tool_output, which is empty in real payloads, so every
# Bash output silently passed through unscanned. These cases assert the hook
# scans .tool_response directly — independent of the helper's payload shape.
echo ""
echo -e "${YELLOW}PostToolUse: Schema regression (.tool_response is the real key)${NC}"

# trunk-ignore-begin(shellcheck/SC2312)
expect_deny_exit0 "scans .tool_response high-entropy string" "${OUTPUT_HOOK}" \
	"$(jq -n --arg c "$(printf 'gG%.0s' {1..100})" \
		'{tool_name: "Bash", tool_response: {stdout: $c, stderr: ""}}')"
expect_deny_exit0 "scans .tool_response named pattern (op://)" "${OUTPUT_HOOK}" \
	"$(jq -n --arg c "leaked: op://vault/item/field" \
		'{tool_name: "Bash", tool_response: {stdout: $c, stderr: ""}}')"
# trunk-ignore(gitleaks/generic-api-key): synthetic ops_ token fixture
_fake_op_trace='+ token=ops_eyJzaWduSW5BZGRyZXNzIjoiZXhhbXBsZS4xcGFzc3dvcmQuY29tIiwidXNlckF1dGgiOnsibWV0aG9kIjoiU1JQZy00MDk2In19'
expect_deny_exit0 "scans .tool_response stderr (bash -x trace path)" "${OUTPUT_HOOK}" \
	"$(jq -n --arg c "${_fake_op_trace}" \
		'{tool_name: "Bash", tool_response: {stdout: "", stderr: $c}}')"
# trunk-ignore-end(shellcheck/SC2312)

# ─── Schema fallback (#6e/#20): payload under a non-tool_response key ────────
# A scanned tool whose payload arrives under a key other than .tool_response
# must still be scanned (otherwise a payload-key drift re-opens full passthrough).
echo ""
echo -e "${YELLOW}PostToolUse: payload-key drift fallback (#20)${NC}"

# With no .tool_response there is nothing to redact in the tool's own shape, so
# the hook must end the turn (decision:block), not emit an empty replacement
# that the harness ignores.
# trunk-ignore-begin(shellcheck/SC2312)
expect_block "secret under .output (not .tool_response) ends the turn" \
	"$(jq -n '{tool_name:"Bash", output:{stdout:"leaked op://vault/item/field"}}')"
expect_block "secret at top level (no tool_response) ends the turn" \
	"$(jq -n '{tool_name:"mcp__github__issue_read", result:"op://vault/item/field"}')"
# trunk-ignore-end(shellcheck/SC2312)
# control: clean .tool_response output still passes (fallback no overreach)
check_output "clean .tool_response still clean" clean "rows: 5"

# ─── Redaction content: the secret must be GONE from updatedToolOutput ────────
echo ""
echo -e "${YELLOW}PostToolUse: redaction replaces the secret, keeps the shape${NC}"

# trunk-ignore-begin(shellcheck/SC2312)
expect_redacted "Bash stdout secret replaced" \
	"$(jq -n '{tool_name:"Bash", tool_response:{stdout:"x op://vault/item/field y", stderr:"", interrupted:false, isImage:false}}')" \
	"op://vault/item/field"
expect_redacted "Read file.content secret replaced" \
	"$(jq -n '{tool_name:"Read", tool_response:{type:"text", file:{filePath:"/repo/a.sh", content:"op://vault/item/field", numLines:1}}}')" \
	"op://vault/item/field"
expect_redacted "MCP array-of-content secret replaced" \
	"$(jq -n '{tool_name:"mcp__github__issue_read", tool_response:[{type:"text", text:"ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmn"}]}')" \
	"ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmn"
# shape keys survive so built-in tools accept the replacement
_shape=$(jq -n '{tool_name:"Read", tool_response:{type:"text", file:{filePath:"/repo/a.sh", content:"op://vault/item/field"}}}' | bash "${OUTPUT_HOOK}" 2>/dev/null)
if jq -e '.hookSpecificOutput.updatedToolOutput | .type == "text" and .file.filePath == "/repo/a.sh"' <<<"${_shape}" >/dev/null 2>&1; then
	PASS=$((PASS + 1))
	echo -e "  ${GREEN}PASS${NC} [shape]: type and filePath preserved"
else
	FAIL=$((FAIL + 1))
	ERRORS+="\n  ${RED}FAIL${NC} [shape]: type/filePath not preserved"
fi
# trunk-ignore-end(shellcheck/SC2312)

# ─── Batch 6: new detections (#16 base64url, #18 gzip, #19 patterns, #30 split) ─
echo ""
echo -e "${YELLOW}PostToolUse: Batch 6 detections${NC}"

# #19 named patterns. Each literal is split with "" so gitleaks' source scan
# doesn't flag the synthetic fixture; bash concatenates to the full token at run
# time, which is what the hook actually sees.
check_output "Slack bot token (xoxb)" deny "xoxb-2401234567-""2409876543210-AbCdEfGhIjKlMnOpQrStUvWx"
check_output "Stripe live secret key" deny "sk_live""_4eC39HqLyjWDarjtT1zdp7dc0000abcd"
check_output "aws_secret_access_key assignment" deny "aws_secret_access_key=wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEYAB"
check_output "Slack webhook URL" deny "https://hooks.slack.com/services/""T00000000/B00000000/XXXXXXXXXXXXXXXXXXXXXXXX"

# #16 url-safe base64 that decodes to a 1Password reference; #18 base64(gzip(...))
b64url=$(printf 'see op://vault/item/field for it' | base64 | tr '+/' '-_' | tr -d '\n')
gzb64=$(printf -- '-----BEGIN ''PRIVATE KEY-----' | gzip | base64 | tr -d '\n')
check_output "#16 base64url blob decodes to op-ref" deny "blob ${b64url}"
check_output "#18 gzip+base64 blob inflates to key header" deny "data ${gzb64}"

# #30 JWT split across a newline — caught only via the whitespace-stripped copy
check_output "#30 JWT split across newline" deny "header eyJhbGciOiJSUzI1NiJ9
.eyJzdWIiOiIxMjM0NTY3ODkwIn0 footer"

# ─── Image blocks: base64 carrier skipped, everything else still scanned ────
echo ""
echo -e "${YELLOW}PostToolUse: image blocks (Read / MCP / API shapes)${NC}"

# ~330-char mixed-case base64: trips the 120-char heuristic if scanned.
img_b64=$(printf 'PNG pixel data 0123456789 abcdefghij KLMNOPQRST %.0s' {1..5} | base64 -w0)
# trunk-ignore-begin(shellcheck/SC2312): command substitution in function args is intentional
expect_allow_raw "Read image output (file.base64) is clean" "${OUTPUT_HOOK}" \
	"$(jq -n --arg b "${img_b64}" '{tool_name: "Read", tool_response: {type: "image", file: {base64: $b, type: "image/png", originalSize: 48213}}}')"
expect_allow_raw "MCP image content block (data) is clean" "${OUTPUT_HOOK}" \
	"$(jq -n --arg b "${img_b64}" '{tool_name: "mcp__tableau__render", tool_response: {content: [{type: "text", text: "rendered"}, {type: "image", data: $b, mimeType: "image/png"}]}}')"
expect_allow_raw "API image block (source.data) is clean" "${OUTPUT_HOOK}" \
	"$(jq -n --arg b "${img_b64}" '{tool_name: "WebFetch", tool_response: {content: [{type: "image", source: {type: "base64", media_type: "image/png", data: $b}}]}}')"
expect_redacted "image block sibling string still scanned" \
	"$(jq -n --arg b "${img_b64}" '{tool_name: "mcp__x__y", tool_response: {content: [{type: "text", text: "see op://vault/item/field"}, {type: "image", data: $b, mimeType: "image/png"}]}}')" \
	"op://vault/item/field"
expect_redacted "image block with plaintext (non-base64) data still scanned" \
	"$(jq -n '{tool_name: "mcp__x__y", tool_response: {content: [{type: "image", data: "leaked op://vault/item/field", mimeType: "image/png"}]}}')" \
	"op://vault/item/field"
expect_redacted "text block with a base64 data field is not exempt" \
	"$(jq -n --arg b "${img_b64}" '{tool_name: "Bash", tool_response: {content: [{type: "text", data: $b}]}}')" \
	"${img_b64}"
# trunk-ignore-end(shellcheck/SC2312)

echo ""
echo -e "${YELLOW}PostToolUse: Asana pagination cursor exemption + Asana PAT${NC}"
# Asana next_page.offset is a JWT-shaped cursor, echoed in next_page.path and
# next_page.uri. It is exempt only as the offset= param of an
# https://app.asana.com/api/ URL in the same output. Every fixture is built at
# run time so this file carries no JWT or PAT shape.
# trunk-ignore-begin(shellcheck/SC2312)
b64u() { printf '%s' "$1" | base64 -w0 | tr '+/' '-_' | tr -d '='; }
cursor="$(b64u '{"typ":"JWT","alg":"HS256"}').$(b64u '{"border_rank":"[\"x\",1]","iat":1700000000}').FAKEsig0fakeSIG1fakeSig2fakeSIG3"
other_jwt="$(b64u '{"alg":"HS256","typ":"JWT"}').$(b64u '{"sub":"someone","iat":1700000001}').OtherFAKEsig0fakeSIG1fake"
opaque="Qm9ndXNDdXJzb3JGb3JUZXN0aW5nT25seU5vdEFTZWNyZXQ$(printf 'aB3xZ9qL%.0s' {1..12})"
pat_v2="2/1200000000000001/1200000000000002"":0123456789abcdef0123456789abcdef"
pat_v1="1/1200000000001"":fedcba9876543210fedcba9876543210"
au="https://app.asana.com/api/1.0/tasks?project=1200000000000001&limit=100"
asana_page() { # $1 cursor, $2 task name
	jq -cn --arg o "$1" --arg u "${au}&offset=$1" --arg n "${2:-Task}" \
		'{data:[{gid:"1",name:$n}], next_page:{offset:$o, path:("/tasks?limit=100&offset="+$o), uri:$u}}'
}
check_output "Asana get_tasks next_page cursor is clean" clean mcp__asana__get_tasks \
	"$(asana_page "${cursor}")"
check_output "Asana opaque 150-char cursor is clean" clean mcp__asana__get_tasks \
	"$(asana_page "${opaque}")"
check_output "Bash print(next_page) python repr is clean" clean \
	"{'offset': '${cursor}', 'path': '/tasks?limit=100&offset=${cursor}', 'uri': '${au}&offset=${cursor}'}"
check_output "fake Asana PAT (2/...) is redacted" deny "ASANA_TOKEN=${pat_v2}"
check_output "fake Asana PAT (1/...) is redacted" deny "ASANA_TOKEN=${pat_v1}"
check_output "fake Asana PAT beside a valid cursor is redacted" deny mcp__asana__get_tasks \
	"$(asana_page "${cursor}" "${pat_v2}")"
check_output "fake Asana PAT as an Asana offset= param is redacted" deny "${au}&offset=${pat_v2}"
check_output "other JWT beside a valid cursor is redacted" deny mcp__asana__get_tasks \
	"$(asana_page "${cursor}" "${other_jwt}")"
check_output "JWT under an offset key, no Asana URL, is redacted" deny "{\"offset\": \"${cursor}\"}"
check_output "JWT offset= on a non-Asana host is redacted" deny \
	"https://evil.example.com/api/1.0/x?offset=${cursor}"
check_output "JWT offset= on app.asana.com.<other> is redacted" deny \
	"https://app.asana.com.evil.example/api/1.0/x?offset=${cursor}"
check_output "JWT offset= behind a URL embedding the Asana URL is redacted" deny \
	"https://evil.example/https://app.asana.com/api/1.0/x?offset=${cursor}"
check_output "JWT offset= on app.asana.com outside /api/ is redacted" deny \
	"https://app.asana.com/0/123?offset=${cursor}"
check_output "different opaque blob beside a valid cursor is redacted" deny \
	"$(asana_page "${cursor}" "${opaque//a/c}")"
# trunk-ignore-end(shellcheck/SC2312)

echo ""
echo -e "${YELLOW}PostToolUse: connector MCP output skips the entropy heuristic${NC}"
# Connector ids and cursors (Outlook AAMk... ids, Drive ~!!~ tokens, Context7
# docs) are long opaque runs, so claude.ai connector and Context7 output gets
# named patterns only. Project MCP servers (logs, file contents) and built-in
# tools keep the heuristic.
opaque_blob=$(printf 'aB3xZ9qL%.0s' {1..20})
mcp_page="{\"uri\":\"mail:///messages/${opaque_blob}\",\"subject\":\"SFTP allowlist\"}"
check_output "opaque blob in connector output is clean" clean \
	mcp__claude_ai_Microsoft_365__outlook_email_search "${mcp_page}"
check_output "opaque blob in Context7 output is clean" clean \
	mcp__context7__query-docs "${mcp_page}"
check_output "same opaque blob in Bash output is redacted" deny "${mcp_page}"
check_output "same opaque blob in project MCP output is redacted" deny \
	mcp__dagster-plus__get_run_logs "${mcp_page}"
check_output "named secret in connector output is redacted" deny mcp__context7__query-docs \
	"token: gh""p_$(printf 'A1b2C3d4E5f6%.0s' {1..3})"

echo ""
echo -e "${YELLOW}PostToolUse: Google API pageToken exemption${NC}"
# A googleapiclient HttpError quotes the request URL. The Directory users.list
# cursor is base64 of userdir_tkn_st<base64>userdir_tkn_end, percent-encoded, so
# the decode pass unwraps a 400-char inner run that trips the entropy heuristic.
# It is exempt only as the pageToken param of a https://*.googleapis.com/ URL.
# trunk-ignore-begin(shellcheck/SC2312)
g_tool=mcp__dagster-plus__get_run_logs
g_url=https://admin.googleapis.com/admin/directory/v1/users
g_cursor=$(printf 'userdir_tkn_st%s==userdir_tkn_end' "$(printf 'kR7+ZqLm3Xw9TbPaVn2Y%.0s' {1..20})" | base64 | tr -d '\n')
g_cursor=${g_cursor//+/%2B}
g_cursor=${g_cursor//\//%2F}
g_cursor=${g_cursor//=/%3D}
g_failure() { # $1 url through ? or &, $2 pageToken, $3 query separator (default &)
	local sep=${3:-&}
	jq -cn --arg m "<HttpError 400 when requesting $1pageToken=$2${sep}maxResults=500${sep}projection=full${sep}alt=json returned \"Request contains an invalid argument.\">" \
		'{items:[{event_type:"STEP_FAILURE",error:{cause:{className:"HttpError",message:$m}}}]}'
}
check_output "Directory HttpError with a double-encoded pageToken is clean" clean "${g_tool}" \
	"$(g_failure "${g_url}?" "${g_cursor}")"
g_esc=$(printf '\\%s' u0026) # JSON-escaped &
check_output "pageToken after a JSON-escaped & separator is clean" clean "${g_tool}" \
	"$(g_failure "${g_url}?customer=my_customer${g_esc}" "${g_cursor}" "${g_esc}")"
check_output "pageToken on a non-Google host is redacted" deny "${g_tool}" \
	"$(g_failure "https://googleapis.com.evil.example/v1/users?" "${g_cursor}")"
check_output "opaque blob beside a Google pageToken is redacted" deny "${g_tool}" \
	"$(g_failure "${g_url}?" "${g_cursor}") ${opaque_blob}"
check_output "opaque blob in another param of a Google URL is redacted" deny "${g_tool}" \
	"$(g_failure "${g_url}?state=${opaque_blob}&" "${g_cursor}")"
check_output "Directory cursor outside a URL is redacted" deny "${g_tool}" \
	"{\"nextPageToken\": \"${g_cursor//%3D/=}\"}"
check_output "named secret inside a Google pageToken is redacted" deny "${g_tool}" \
	"$(g_failure "${g_url}?" "gh""p_$(printf 'A1b2C3d4E5f6%.0s' {1..3})")"
# trunk-ignore-end(shellcheck/SC2312)

echo -e "${YELLOW}PostToolUse: GCP audit-log tokenPrefix + service_account resource${NC}"
# iamcredentials audit entries carry a truncated caller-token prefix under
# tokenPrefix and resource.type "service_account". Both must come through; a
# full token, under that key or beside it, must not. Fixtures are built at run
# time so this file carries no token shape.
# trunk-ignore-begin(shellcheck/SC2312)
gcp_tool="mcp__gcp-observability__list_log_entries"
gcp_pfx="ya""29.c.c0ASRK0Gb$(printf 'Ab9_%.0s' {1..5})x"
gcp_tok="ya""29.a0AfB_$(printf 'xY7zQ2pL-%.0s' {1..12})"
gcp_entry() { # $1 tokenPrefix value
	jq -cn --arg p "$1" '[{protoPayload:{authenticationInfo:{loggableShortLivedCredential:{oauthToken:{tokenPrefix:$p}}}},
	  resource:{labels:{project_id:"p"}, type:"service_account"}}]'
}
check_output "GCP audit entry (compact) is clean" clean "${gcp_tool}" "$(gcp_entry "${gcp_pfx}")"
check_output "GCP audit entry (pretty) is clean" clean "${gcp_tool}" "$(gcp_entry "${gcp_pfx}" | jq .)"
check_output "GCP audit entry (type before labels) is clean" clean "${gcp_tool}" \
	"$(gcp_entry "${gcp_pfx}" | jq -c '.[0].resource = {type: "service_account", labels: {project_id: "p"}}')"
check_output "full token under tokenPrefix is redacted" deny "${gcp_tool}" "$(gcp_entry "${gcp_tok}")"
check_output "full token beside an audit entry is redacted" deny "${gcp_tool}" "$(gcp_entry "${gcp_pfx}") ${gcp_tok}"
# trunk-ignore-end(shellcheck/SC2312)

# The GCP resource-name exemption caps each segment, so a blob inside one trips.
check_output "opaque blob inside a GCP resource path still redacted" deny mcp__gcp-observability__list_log_entries \
	"projects/p/secrets/s/versions/$(printf 'gG%.0s' {1..65})"

# The dbt Cloud S3-key exemption needs both /account=<id>/ and run=<uuid>.
gg60=$(printf 'gG%.0s' {1..30})
check_output "blob with /account= but no run uuid still redacted" deny mcp__dbt__get_job_run_details \
	"${gg60}/account=x/${gg60}${gg60}"
check_output "blob with a run uuid but no /account= still redacted" deny mcp__dbt__get_job_run_details \
	"${gg60}${gg60}/run=0f3a9c2e-7b1d-4e8a-9c6f-2d5b8e1a7c40/${gg60}"

# The VPC-SC exemption blanks only the troubleshoot token key's value.
vpcsc_tok="${gg60}${gg60}${gg60}"
check_output "blob beside an exempted VPC-SC token still redacted" deny mcp__gcp-observability__list_log_entries \
	"{\"vpcServiceControlsTroubleshootToken\":\"${vpcsc_tok}\",\"note\":\"${gg60}${gg60}\"}"
check_output "same blob under a non-exempt key still redacted" deny mcp__gcp-observability__list_log_entries \
	"{\"debugToken\":\"${vpcsc_tok}\"}"
check_output "key that only ends in troubleshootToken still redacted" deny mcp__gcp-observability__list_log_entries \
	"{\"debug_troubleshootToken\":\"${vpcsc_tok}\"}"

print_summary "Output Scanner"
