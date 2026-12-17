#!/bin/bash
# Renders slapd.conf from the environment and the mounted bind-password file,
# then runs slapd in the foreground on ldap://:1389/.
# The password goes only into the rendered file (mode 0600, owned by this
# user), never into argv or the environment.
set -euo pipefail
shopt -s inherit_errexit

: "${LDAP_HOST:?}" "${LDAP_PORT:?}" "${LDAP_BIND_DN:?}"
: "${LDAP_BIND_PASSWORD_FILE:?}"
ca_file="${LDAP_CA_FILE:-/etc/ssl/certs/ca-certificates.crt}"
# demand verifies the AD certificate chain and that it names LDAP_HOST, a DNS
# name (the pod's hostAliases maps it to AD's IP). Setting
# LDAP_TLS_REQCERT=allow skips both checks, so a spoofed
# upstream could collect the bind password; use it only as a deliberate,
# temporary exception.
tls_reqcert="${LDAP_TLS_REQCERT:-demand}"
run_dir="${SLAPD_RUN_DIR:-/tmp/slapd}"

case "${tls_reqcert}" in
demand | allow) ;;
*)
	echo "LDAP_TLS_REQCERT must be demand or allow" >&2
	exit 1
	;;
esac
# both land unescaped inside the quoted uri value
[[ ${LDAP_HOST} =~ ^[0-9A-Za-z.:-]+$ ]] || {
	echo "LDAP_HOST has unexpected characters" >&2
	exit 1
}
[[ ${LDAP_PORT} =~ ^[0-9]+$ ]] || {
	echo "LDAP_PORT must be a number" >&2
	exit 1
}
test -r "${ca_file}"

password="$(cat "${LDAP_BIND_PASSWORD_FILE}")"
if [[ -z ${password} || ${password} == *$'\n'* ]]; then
	echo "bind password file must hold one non-empty line" >&2
	exit 1
fi

# slapd.conf quoted values treat backslash as an escape character
quote() {
	local s="${1//\\/\\\\}"
	printf '%s' "${s//\"/\\\"}"
}

umask 077
mkdir -p "${run_dir}"
conf="$(</usr/local/share/ldap-proxy/slapd.conf.tpl)"
# quoted replacements keep & literal (bash 5.2 patsub_replacement)
conf="${conf//@RUN_DIR@/"${run_dir}"}"
conf="${conf//@LDAP_HOST@/"${LDAP_HOST}"}"
conf="${conf//@LDAP_PORT@/"${LDAP_PORT}"}"
conf="${conf//@CA_FILE@/"$(quote "${ca_file}")"}"
conf="${conf//@TLS_REQCERT@/"${tls_reqcert}"}"
conf="${conf//@BIND_DN@/"$(quote "${LDAP_BIND_DN}")"}"
conf="${conf//@BIND_PASSWORD@/"$(quote "${password}")"}"
unset password
# explicit chmod too: a default ACL on the directory overrides umask
: >"${run_dir}/slapd.conf"
chmod 600 "${run_dir}/slapd.conf"
printf '%s\n' "${conf}" >"${run_dir}/slapd.conf"
unset conf

# -d none: stay in the foreground and log only errors (stats would log search
# filters and DNs)
exec /usr/sbin/slapd -d none -h "ldap://:1389/" -f "${run_dir}/slapd.conf"
