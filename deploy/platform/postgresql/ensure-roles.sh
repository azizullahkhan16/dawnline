#!/bin/sh
# Runs inside the PostgreSQL container each time it starts (the postStart hook in
# postgresql.yaml). For every file in USERS_DIR it makes sure that a role with the file's
# name exists and sets the role's password to the file's content. A role named in
# CREATEDB_ROLES (names separated by spaces) is allowed to create databases; every other
# role gets one database with its own name.
#
# On every start, and not once: after a cluster rebuild the data folder comes back with the
# old passwords, while External Secrets has generated new ones.
set -eu

readonly USERS_DIR="/etc/postgresql-users"
# Replaying changes after a hard stop can take longer than a normal start.
readonly START_TIMEOUT_SECONDS=300

# 127.0.0.1, not the socket: during first-time setup the image runs a temporary server that
# answers only on the socket and is stopped again (docker-entrypoint.sh of the image).
# The user is named because PostgreSQL otherwise logs an error about the unknown role "root".
waited=0
until pg_isready --host=127.0.0.1 --username=postgres --quiet; do
  if [ "${waited}" -ge "${START_TIMEOUT_SECONDS}" ]; then
    echo "PostgreSQL did not accept connections within ${START_TIMEOUT_SECONDS} seconds" >&2
    exit 1
  fi
  sleep 1
  waited=$((waited + 1))
done

for password_file in "${USERS_DIR}"/*; do
  name="$(basename "${password_file}")"
  case " ${CREATEDB_ROLES:-} " in
    *" ${name} "*) creates_databases=true ;;
    *) creates_databases=false ;;
  esac
  # The image lets a connection from inside the container in without a password, which is
  # what lets this script replace a password it does not know. The password is read from
  # its file by psql, so it never shows in the container's list of processes.
  psql --host=127.0.0.1 --username=postgres --no-password --quiet \
    --set=ON_ERROR_STOP=1 --set=name="${name}" --set=password_file="${password_file}" \
    --set=creates_databases="${creates_databases}" <<'SQL'
\set password `cat :'password_file'`
SELECT format('CREATE ROLE %I LOGIN', :'name')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'name') \gexec
ALTER ROLE :"name" PASSWORD :'password';
\if :creates_databases
ALTER ROLE :"name" CREATEDB;
\else
SELECT format('CREATE DATABASE %I OWNER %I', :'name', :'name')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'name') \gexec
\endif
SQL
done
