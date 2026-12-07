#!/bin/sh
# Sourced by the official Postgres image during first initialization.
# psql reads the application password from its environment, keeping it out of argv.
# Invoke psql as the bootstrap admin against the new database; stop immediately on SQL errors.
# The quoted heredoc marker prevents the shell from expanding SQL text or passwords.
psql --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
-- Read the application password into a psql variable from the container environment.
\getenv workspace_password WORKSPACE_DB_PASSWORD
-- Create a login that cannot act as superuser, create databases or create roles.
-- The psql quoted-variable syntax escapes the password as a SQL string literal.
CREATE ROLE workspace LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'workspace_password';
-- Give the application ownership of its own database so it can apply schema migrations.
ALTER DATABASE workspace OWNER TO workspace;
SQL
