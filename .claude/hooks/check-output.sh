#!/bin/bash
# PostToolUse hook: scans tool output for patterns that look like leaked secrets.
# Defense-in-depth — catches secrets that slip past the PreToolUse hook.

input=$(cat)

# PostToolUse ignores hookSpecificOutput.permissionDecision (PreToolUse-only).
# The only way to keep secret material out of the model's context here is
# updatedToolOutput, which REPLACES the tool result. Redact every string leaf of
# tool_response but keep the shape keys `type` and `filePath`: a built-in tool's
# replacement that fails its output schema is silently ignored and the original
# output is shown. additionalContext tells Claude what happened.
emit_redacted() {
	# Payload-key drift (#20): the scan below reads the whole payload when
	# .tool_response is absent, but a replacement built from {} fails the tool's
	# output schema and the harness shows the ORIGINAL. Nothing to redact safely,
	# so fail closed and end the turn instead.
	jq -e 'has("tool_response")' >/dev/null 2>&1 <<<"${input}" || deny_output

	jq -c --arg r "$1" '
    def redact: if type == "object" then with_entries(if (.key | IN("type", "filePath")) then . else .value |= redact end)
      elif type == "array" then map(redact)
      elif type == "string" then "[redacted: secret material]" else . end;
    {hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $r,
      updatedToolOutput: ((.tool_response // {}) | redact)}}' <<<"${input}"

	exit 0
}

emit_span_redacted() {
	# $1: newline-separated runs the entropy heuristic flagged; $2: the note.
	# Replace each run in place so sibling strings (endpoints, versions) survive.
	# A run that is not a literal substring of some tool_response string (it came
	# from the decode pass or a rewritten copy of the corpus) cannot be located,
	# so fall back to redacting every string.
	local out
	# Longest run first: a shorter run that is a prefix of a longer one would
	# otherwise split it and leave the tail. A missing tool_response has no
	# leaves, so the any() test also routes it to the fallback.
	# redact keeps the type/filePath exemption in step with emit_redacted.
	out=$(jq -c --arg runs "$1" --arg r "$2" '
    ($runs | split("\n") | map(select(length > 0)) | sort_by(-length)) as $rs
    | .tool_response as $t | [$t | .. | strings] as $leaves
    | if any($rs[]; . as $x | all($leaves[]; index($x) == null)) then empty
      else
        def redact: if type == "object" then with_entries(if (.key | IN("type", "filePath")) then . else .value |= redact end)
          elif type == "array" then map(redact)
          elif type == "string" then reduce $rs[] as $x (.; split($x) | join("[redacted: secret material]")) else . end;
        {hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $r, updatedToolOutput: ($t | redact)}}
      end' <<<"${input}") || out=""
	[[ -n ${out} ]] || emit_redacted "$2"
	printf '%s\n' "${out}"
	exit 0
}

deny_output() {
	# Nothing parsable to redact: end the turn with a visible warning instead.
	echo '{"decision": "block", "reason": "⛔ Output blocked — unscannable input or secret material"}'
	exit 0
}

# Fail closed on input this hook cannot understand (empty stdin, unparseable
# JSON, non-object frame, or missing/empty tool_name) — otherwise a nonstandard
# envelope skips scanning entirely and re-opens full passthrough.
if [[ -z ${input} ]] || ! jq -e 'type == "object"' >/dev/null 2>&1 <<<"${input}"; then
	deny_output
fi

tool_name=$(jq -r '.tool_name // ""' <<<"${input}")
# Normalize once: lowercase + strip all whitespace so a re-cased name cannot
# skip the scan gate below (pure parameter expansion — no subshell/pipeline).
tool_name=${tool_name,,}
tool_name=${tool_name//[[:space:]]/}

if [[ -z ${tool_name} ]]; then
	deny_output
fi

# Scan output from tools that can return sensitive content (names normalized)
[[ ! ${tool_name} =~ ^(bash|read|grep|glob|notebookedit|webfetch|websearch|mcp__.*)$ ]] && exit 0

# Extract all string values from tool_response (Claude Code's PostToolUse payload
# key). Fall back to the whole payload when .tool_response is absent so a
# payload-key drift (content under a different key) can't skip scanning (#20).
# Image blocks carry the rendered picture as base64 — Read returns
# {type:"image", file:{base64}}, MCP tools {type:"image", data}, the API
# {type:"image", source:{data}} — and any real image trips the 120-char
# heuristic. Drop ONLY that carrier, and only when it is base64-shaped; every
# sibling string (paths, mime types, a plaintext data field) is still scanned.
combined=$(jq -r '
  def is_b64: type == "string" and test("^[A-Za-z0-9+/=[:space:]]+$");
  def carrier(f): (try f catch null) // null;
  def strip_images:
    if type == "object" then
      (if .type == "image" then
         (if (carrier(.file.base64) | is_b64) then del(.file.base64) else . end)
         | (if (carrier(.data) | is_b64) then del(.data) else . end)
         | (if (carrier(.source.data) | is_b64) then del(.source.data) else . end)
       else . end)
      | with_entries(.value |= strip_images)
    elif type == "array" then map(strip_images) else . end;
  [(.tool_response // .) | strip_images | .. | strings] | join(" ")' <<<"${input}")

# Asana pagination cursors: next_page.offset (echoed in next_page.path and .uri)
# is an opaque JWT-shaped token that trips secret_re, jwt_re and the entropy
# heuristic, so a cursor could never be read back to fetch the next page. Exempt
# a token only when it is the offset= query param of an https://app.asana.com/api/
# URL in this same output, then delete that exact token everywhere in the corpus
# (the bare offset field, the path copy). The token charset excludes `/` and
# `:`, so an Asana PAT is never captured; the 16-char floor stops a short value
# from deleting unrelated text. Runs before the decode pass so the cursor's
# base64 segments are not decoded and re-scanned either.
asana_url_re='(^|[^A-Za-z0-9._/:-])https://app\.asana\.com/api/[^[:space:]"<>'"'"']*([?&]|\\u0026)offset=[A-Za-z0-9_.=-]{16,}'
asana_urls=$(echo "${combined}" | grep -oE "${asana_url_re}" || true)
while read -r asana_url; do
	[[ -n ${asana_url} ]] || continue
	cursor=${asana_url##*offset=}
	combined=${combined//"${cursor}"/}
done <<<"${asana_urls}"

# Google API pagination cursors: a googleapiclient HttpError message quotes the
# request URL, and a users.list page past the first carries pageToken=<opaque
# cursor>. The Directory cursor is base64 of userdir_tkn_st<base64>userdir_tkn_end,
# so the decode pass below unwraps a ~400-char inner run and the entropy
# heuristic redacts the whole failure. Keep the value out of the decode pass and
# the entropy heuristic only when it is the pageToken query param of a
# https://*.googleapis.com/ URL; secret_re still scans it raw. %XX escapes stay
# in the token so a percent-encoded cursor is caught whole.
# ponytail: any value parked in pageToken= of a googleapis URL skips decoding and
# the entropy heuristic (named patterns still apply); same ceiling as Asana.
google_url_re='https://[a-z0-9.-]*\.googleapis\.com/[^[:space:]"<>'"'"']*([?&]|\\u0026)pageToken=([A-Za-z0-9_=-]|%[0-9A-Fa-f]{2}){16,}'
google_urls=$(echo "${combined}" | grep -oE "${google_url_re}" || true)
page_tokens=()
while read -r google_url; do
	[[ -n ${google_url} ]] && page_tokens+=("pageToken=${google_url##*pageToken=}")
done <<<"${google_urls}"

# GCP audit logs: authenticationInfo.loggableShortLivedCredential.oauthToken.tokenPrefix
# is a truncated prefix of the caller's access token, not a usable credential, but
# it trips the ya29 alternative in secret_re. Delete the value only under a
# tokenPrefix key (JSON or YAML) and only up to 40 chars, so a full token stays caught.
[[ ${combined} == *tokenPrefix* ]] && combined=$(echo "${combined}" | sed -E 's/(tokenPrefix"?[[:space:]]*:[[:space:]]*"?)ya29\.[A-Za-z0-9._-]{1,40}([^A-Za-z0-9._-]|$)/\1\2/g')

decode_input=${combined}
for page_token in "${page_tokens[@]}"; do
	decode_input=${decode_input//"${page_token}"/pageToken=}
done

# Decode candidate blobs and re-scan (catches encoded secrets). Two explicit
# passes — standard base64 and url-safe base64 (#16) — so path separators aren't
# conflated with the alphabet. Floor 24 covers real token formats (128-bit key =
# 22+ chars, JWT header = 24+) while avoiding decode noise from short ids (#17).
# Each blob is also base64-then-gunzip decoded (#18), size-capped to 64 KB so a
# gzip bomb can't exhaust memory.
std_blobs=$(echo "${decode_input}" | grep -oE '[A-Za-z0-9+/]{24,}={0,2}' || true)
url_blobs=$(echo "${decode_input}" | grep -oE '[A-Za-z0-9_-]{24,}' || true)
if [[ -n ${std_blobs} || -n ${url_blobs} ]]; then
	# tr '_-' '/+' is a no-op on standard blobs and normalizes url-safe ones.
	# trunk-ignore(shellcheck/SC2312): read returns 1 at EOF to terminate the loop — expected
	decoded=$(printf '%s\n%s\n' "${std_blobs}" "${url_blobs}" | while read -r blob; do
		printf '%s' "${blob}" | tr '_-' '/+' | base64 -d 2>/dev/null || true
	done | tr -d '\0')
	[[ -n ${decoded} ]] && combined="${combined} ${decoded}"
	# trunk-ignore(shellcheck/SC2312): read returns 1 at EOF to terminate the loop — expected
	inflated=$(printf '%s\n%s\n' "${std_blobs}" "${url_blobs}" | while read -r blob; do
		printf '%s' "${blob}" | tr '_-' '/+' | base64 -d 2>/dev/null | gunzip -c 2>/dev/null | head -c 65536 || true
	done | tr -d '\0')
	[[ -n ${inflated} ]] && combined="${combined} ${inflated}"
fi

# Whitespace-stripped copy catches a token split across newlines/spaces (#30).
stripped=${combined//[[:space:]]/}

# Named secret patterns. Mirrors check-sensitive.sh Section 4 — update BOTH if
# adding a token type. Adds (Batch 6, #19): Slack (xox*), Stripe (sk/rk_live),
# Slack webhook, and contextual aws_secret_access_key. A generic
# key/secret/token=<value> rule was trialed but BACKED OUT — it false-positived
# on doc placeholders (e.g. "password: enter-your-password-here"); the
# high-entropy heuristic below still catches opaque values (not in connector
# output; see the heuristic's gate).
# service_account alone is not a key: GCP audit entries carry resource.type
# service_account. The alternative requires "project_id" right after it, as in
# Google key files.
secret_re='op://[^/{}[:space:]]+/|-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|PRIVATE KEY-----|AIza[0-9A-Za-z_-]{35}|ya29\.[0-9A-Za-z_-]+|goog_[a-zA-Z0-9_-]+|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}|ops_eyJ[A-Za-z0-9_-]{50,}|AKIA[0-9A-Z]{16}|(postgres(ql)?|mysql|mongodb(\+srv)?)://[^[:space:]]+:[^[:space:]]+@|"type"[[:space:]]*:[[:space:]]*"service_account"[[:space:]]*,[[:space:]]*"project_id"|gh[pusor]_[A-Za-z0-9_]{36,}|github_pat_[A-Za-z0-9_]{22,}|xox[baprs]-[0-9A-Za-z-]{10,}|\b(sk|rk)_(live|test)_[0-9A-Za-z]{16,}|hooks\.slack\.com/services/[A-Za-z0-9/]+|aws_secret_access_key["[:space:]:=]+[A-Za-z0-9/+]{40}'

# Asana PAT: 1/<gid>:<32 hex> (legacy) or 2/<gid>/<gid>:<32 hex>. Mirrored in
# check-sensitive.sh Section 4.
secret_re="${secret_re}"'|\b[12]/[0-9]+(/[0-9]+)?:[0-9a-f]{32}\b'

# On the whitespace-stripped copy scan ONLY the JWT pattern (the realistic
# token-split-across-newline case, #30) — not the full set, which would
# false-positive when stripping merges adjacent lines. Known limitation: a
# Slack/Stripe token split across a newline is not reassembled here.
jwt_re='eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}'
if echo "${combined}" | grep -qiE "${secret_re}" || echo "${stripped}" | grep -qiE "${jwt_re}"; then
	emit_redacted "⛔ Tool output contained secret material — redacted by check-output.sh"
fi

# Heuristic: long high-entropy strings not already matched. Strip base64 image
# data-URIs and ignore pure-hex runs (checksums/hashes) to cut false positives
# (#29) while still catching opaque encoded-secret blobs. A run with no case
# mix is an identifier, path, or hash, not an encoded blob: dot-free dbt paths
# (target/compiled/kipptaf/models/<a>/<b>/tests/dbt_utils_unique_combination_o_<hex>)
# reach 120 chars, while a random 120-char base64 string is single-case with
# p = (38/64)^120 ~ 1e-27. A run with an underscore at least every 24 chars is
# a snake_case identifier: dagster-dbt asset check names embed Title_Case dbt
# column names (135-290 chars, mixed case, a `_` every ~5 chars). Random
# url-safe base64 has a `_` only 1 char in 64: simulated exemption rate 1.6e-4
# at 120 chars, 0 in 200k at 160+. A run with a `_`, `-` or `/` at least every
# 16 chars is a path or slug: GitHub blob URLs for claude-* branches run
# 129-169 chars past `github.com`, mixed case from the org name. Random url-safe
# base64 passes that test at 2e-5 (120 chars), 0 in 200k at 160.
# A run with Hive-style /account=<id>/.../run=<uuid> segments is a dbt Cloud
# S3 object key (artifact_s3_path, run_steps[].log_path, debug_log_path from
# get_job_run_details): the opaque account id defeats the separator test. It
# is a bare key, not a signed URL, so it grants nothing without AWS creds.
# shortcut: a secret inside the same run as such a key skips this heuristic
# (named patterns still apply); scope it by tool name if that ever matters.
# ponytail: case-mix + separator-spacing tests, not Shannon entropy; an
# entropy floor would stop flagging the 1-bit/char gG fixture in the scanner
# suite, so revisit that fixture before switching.
entropy_input=$(echo "${combined}" | sed -E 's#data:[^,[:space:]]*;base64,[A-Za-z0-9+/=]+##g')
for page_token in "${page_tokens[@]}"; do
	entropy_input=${entropy_input//"${page_token}"/pageToken=}
done

# VPC Service Controls audit metadata (cloudaudit.googleapis.com/policy log)
# carries a vpcServiceControlsTroubleshootToken / troubleshootToken: an opaque
# id Google's troubleshooter decodes, not a credential, and long enough to trip
# the run test below. Blank only that key's value; named patterns still scan it.
[[ ${entropy_input} == *roubleshootToken* ]] && entropy_input=$(echo "${entropy_input}" | sed -E 's#(\\?"(vpcServiceControlsT|t)roubleshootToken\\?"[[:space:]]*:[[:space:]]*\\?")[A-Za-z0-9+/=_-]+#\1#g')

# Dagster multi-partition cursors (Dagster+ list_asset_partition_keys) are
# base64 of {"last_seen_key": {<dimension>: <key>, ...}}, 130+ chars for two
# dimensions. Blank a whole run only when all of it decodes to exactly that shape
# with short string values; the decode pass above already sent the decoded keys
# through the named patterns. base64 -d prints what it decoded before a bad
# char, so only a run in the standard alphabet with trailing padding qualifies.
[[ ${combined} == *last_seen_key* ]] && while read -r run; do
	[[ ${run} =~ ^[A-Za-z0-9+/]+={0,2}$ ]] || continue
	# trunk-ignore(shellcheck/SC2312): a failed decode or parse means "not a cursor"
	printf '%s' "${run}" | base64 -d 2>/dev/null | jq -e 'type == "object" and keys == ["last_seen_key"] and (.last_seen_key | type == "object" and all(.[]; type == "string" and length <= 64))' >/dev/null 2>&1 &&
		entropy_input=${entropy_input//"${run}"/}
done < <(echo "${entropy_input}" | grep -oE '[A-Za-z0-9+/=_-]{120,}' || true)

# Dagster partition paths in GCS (teamster get_partition_key_path) carry
# Hive-style _dagster_partition_<dimension>=<key> segments, and a static key such
# as Grade3FASTELAReading defeats the separator test below. Blank only a key of
# at most 64 chars, the GCP segment cap, so a longer blob there still trips.
[[ ${entropy_input} == *_dagster_partition_* ]] && entropy_input=$(echo "${entropy_input}" | sed -E 's#(_dagster_partition_[a-z0-9_]+=)[A-Za-z0-9+=_.-]{1,64}(/|$|[^A-Za-z0-9+=_.-])#\1\2#g')

# Connector output skips this heuristic: claude.ai connector and Context7 ids and
# cursors (Outlook, Drive) are long opaque runs. Named patterns above still scan
# it. Project MCP servers (logs, file contents) keep the heuristic.
# A run shaped like a GCP resource name (projects|organizations|folders/<id>/...,
# optionally after a URL tail such as com/v1/) is an identifier: Cloud Logging
# operation names pass 120 chars, mixed case from collection names such as
# workloadIdentityPools. Segments cap at 64 chars, so a blob inside one still trips.
long_runs=$(echo "${entropy_input}" | grep -oE '[A-Za-z0-9+/=_-]{120,}' || true)
if [[ ${tool_name} != mcp__claude_ai_* && ${tool_name} != mcp__context7__* &&
	${tool_name} != mcp__plugin_context7_* && -n ${long_runs} ]]; then
	hot_runs=$(echo "${long_runs}" | grep -vE '^[0-9a-fA-F]+$|^[^a-z]*$|^[^A-Z]*$|^([^_]{0,23}_+)*[^_]{0,23}$|^([^_/-]{0,15}[_/-]+)*[^_/-]{0,15}$|/account=[A-Za-z0-9_]+/(.+/)?run=[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(/|$)|^([a-z0-9]{1,8}/)*(projects|organizations|folders)/([A-Za-z0-9_-]{1,64}/)*[A-Za-z0-9_-]{1,64}$' || true)
	if [[ -n ${hot_runs} ]]; then
		emit_span_redacted "${hot_runs}" "⛔ Tool output contained a high-entropy string (possible encoded secret); that string was replaced with [redacted: secret material] by check-output.sh"
	fi
fi
