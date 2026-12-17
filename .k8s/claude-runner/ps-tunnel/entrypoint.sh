#!/bin/sh
# Holds the PowerSchool SSH login and exposes the Oracle listener on 1521.
# The password comes from a mounted file (sshpass -f), never argv or the
# environment, so it does not show in ps.
set -eu

: "${SSH_HOST:?}" "${SSH_PORT:?}" "${SSH_USER:?}" "${REMOTE_BIND_HOST:?}"
: "${SSH_PASSWORD_FILE:?}"
test -r "${SSH_PASSWORD_FILE}"
test -r /etc/ps-tunnel/known_hosts

# PowerSchool's SSH server offers only the legacy ssh-rsa host key.
exec sshpass -f "${SSH_PASSWORD_FILE}" ssh -N \
	-o HostKeyAlgorithms=+ssh-rsa \
	-o PubkeyAcceptedAlgorithms=+ssh-rsa \
	-o StrictHostKeyChecking=yes \
	-o UserKnownHostsFile=/etc/ps-tunnel/known_hosts \
	-o ServerAliveInterval=30 \
	-o ExitOnForwardFailure=yes \
	-L "0.0.0.0:1521:${REMOTE_BIND_HOST}:1521" \
	-p "${SSH_PORT}" "${SSH_USER}@${SSH_HOST}"
