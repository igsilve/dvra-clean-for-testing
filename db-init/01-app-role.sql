-- Creates the least-privilege role the application serves requests with.
--
-- The cluster owner (the migration account) runs this once at first start.
-- The application role gets row-level DML on the application schema and
-- nothing else: no DDL, no superuser, no rights on objects created later by
-- anyone other than the owner.

\set app_user `echo "$APP_DB_USER"`
\set app_password `cat /run/secrets/postgres_password`
\set db_name `echo "$POSTGRES_DB"`

CREATE ROLE :"app_user" LOGIN PASSWORD :'app_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;

-- Connect and read the schema, but not create objects in it.
GRANT CONNECT ON DATABASE :"db_name" TO :"app_user";
GRANT USAGE ON SCHEMA public TO :"app_user";
REVOKE CREATE ON SCHEMA public FROM :"app_user";
REVOKE ALL ON SCHEMA public FROM PUBLIC;

-- DML on the application's own tables only.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"app_user";
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO :"app_user";

-- Tables the migration account creates later are covered by the same grant,
-- so a new migration does not silently leave the app without access or hand
-- it ownership.
ALTER DEFAULT PRIVILEGES FOR ROLE CURRENT_USER IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE CURRENT_USER IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO :"app_user";
