# Rendered by entrypoint.sh; @NAME@ placeholders are filled from the
# environment and the mounted bind-password file.

# slapd answers the rootDSE and schema reads itself (the client connects with
# get_info=ALL), so it needs the AD attribute types; msuser.schema has them.
# msuser.schema uses homeDirectory and nisMapName, which only nis.schema
# defines; slapd refuses to start on an unknown attribute type.
include /etc/ldap/schema/core.schema
include /etc/ldap/schema/cosine.schema
include /etc/ldap/schema/inetorgperson.schema
include /etc/ldap/schema/nis.schema
include /etc/ldap/schema/msuser.schema

modulepath /usr/lib/ldap
moduleload back_ldap

pidfile @RUN_DIR@/slapd.pid
argsfile @RUN_DIR@/slapd.args

database ldap
# matches search_base in src/teamster/code_locations/kipptaf/ldap/assets.py
suffix "dc=teamschools,dc=kipp,dc=org"
readonly on
uri "ldaps://@LDAP_HOST@:@LDAP_PORT@"
# AD returns referrals to hosts the proxy's egress does not allow; hand them to
# the client as prod sees them instead of chasing them here.
chase-referrals no

# TLS settings appear twice: the idassert connection reads its own, not the
# tls line's.
tls ldaps tls_cacert="@CA_FILE@" tls_reqcert=@TLS_REQCERT@

# mode=none binds upstream as the service account and sends no proxied-authz
# control, which AD does not implement. "dn.regex:.*" lets anonymous clients
# use it; without it back-ldap refuses them (prescriptive default).
idassert-bind bindmethod=simple binddn="@BIND_DN@" credentials="@BIND_PASSWORD@" mode=none tls_cacert="@CA_FILE@" tls_reqcert=@TLS_REQCERT@
idassert-authzFrom "dn.regex:.*"
