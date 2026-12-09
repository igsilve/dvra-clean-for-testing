#!/bin/sh
# Provision least-privilege database roles (SD Elements T19).
#
# Run once by the postgres image's entrypoint, on an empty data directory,
# as the instance superuser. Three accounts come out of it:
#
#   POSTGRES_USER                  the superuser, used only to run this script
#                                  and by an operator; never by the service
#   POSTGRES_MIGRATION_USER        owns the schema and may run DDL; used by the
#                                  one-shot migrate service
#   POSTGRES_APP_USER              the runtime account: DML on application
#                                  tables, no DDL, no superuser
#
# Previously the service connected as POSTGRES_USER, which the postgres image
# creates as the instance superuser. Any SQL injection or compromised handler
# therefore had full control of the database. Parameterised queries do not
# help with that; only the grants below do.
set -eu

: "${POSTGRES_MIGRATION_USER:?POSTGRES_MIGRATION_USER must be set}"
: "${POSTGRES_MIGRATION_PASSWORD:?POSTGRES_MIGRATION_PASSWORD must be set}"
: "${POSTGRES_APP_USER:?POSTGRES_APP_USER must be set}"
: "${POSTGRES_APP_PASSWORD:?POSTGRES_APP_PASSWORD must be set}"

# Values are passed as psql variables and quoted by psql itself -- :"name" as
# an identifier and :'name' as a literal -- so a password containing a quote
# cannot terminate the statement and inject SQL into this provisioning step.
psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" \
     --dbname "$POSTGRES_DB" \
     -v migration_user="$POSTGRES_MIGRATION_USER" \
     -v migration_password="$POSTGRES_MIGRATION_PASSWORD" \
     -v app_user="$POSTGRES_APP_USER" \
     -v app_password="$POSTGRES_APP_PASSWORD" \
     -v db_name="$POSTGRES_DB" <<'SQL'
CREATE ROLE :"migration_user" LOGIN PASSWORD :'migration_password';
CREATE ROLE :"app_user" LOGIN PASSWORD :'app_password';

-- Nobody creates objects in public by default. Granted back to the migration
-- role only, so DDL has exactly one way in.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON DATABASE :"db_name" FROM PUBLIC;

GRANT CONNECT ON DATABASE :"db_name" TO :"migration_user", :"app_user";
GRANT USAGE ON SCHEMA public TO :"migration_user", :"app_user";
GRANT CREATE ON SCHEMA public TO :"migration_user";

-- The migration role owns the schema, so it owns every table alembic creates.
ALTER SCHEMA public OWNER TO :"migration_user";

-- The runtime account gets row-level work and nothing else. Granted through
-- default privileges as well, so tables a future migration adds are covered
-- without anyone remembering to come back here.
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_user" IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_user" IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO :"app_user";

-- And for anything that already exists at this point.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"app_user";
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO :"app_user";

-- The runtime account must not be able to execute arbitrary routines either.
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
SQL

echo "T19: provisioned migration and runtime roles with least privilege"
