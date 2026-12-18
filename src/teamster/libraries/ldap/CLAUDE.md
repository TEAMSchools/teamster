# CLAUDE.md — `teamster/libraries/ldap/`

Dagster asset and resource for **LDAP/Active Directory** — used to sync staff
directory data (user accounts, group memberships, role assignments) from the
district's AD instance.

## Factory: `build_ldap_asset()`

Produces a non-partitioned GCS Avro asset. Runs an LDAP search with configurable
`search_base`, `search_filter`, and `attributes` list.

Post-processes results: multi-value attributes (e.g., `member`, `memberOf`,
`proxyAddresses`) are kept as lists; datetime attributes (Windows LDAP timestamp
format) are converted to ISO strings.

## Resource: `LdapResource`

NTLM-authenticated LDAP3 connection over SSL. AD's certificate is publicly
issued, so it is verified against certifi's bundle. ldap3 matches only DNS
names, so when `host` is an IP, `server_name` must be a DNS name on the
certificate. `search()` paginates via LDAP paged results control and returns all
entries as dicts.
