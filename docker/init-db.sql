-- Executed once by the PostgreSQL superuser, inside the new project database.
-- Passwords are read on the server; no secrets in shell arguments or SQL logs.
SELECT format('CREATE ROLE aac_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L',
              btrim(pg_read_file('/run/secrets/db_migrator_password'), E' \n\r\t')) \gexec
SELECT format('CREATE ROLE aac_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L',
              btrim(pg_read_file('/run/secrets/db_runtime_password'), E' \n\r\t')) \gexec
REVOKE ALL ON DATABASE :"DBNAME" FROM PUBLIC;
SELECT format('GRANT CONNECT ON DATABASE %I TO aac_migrator, aac_runtime', current_database()) \gexec
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA app AUTHORIZATION aac_migrator;
GRANT USAGE ON SCHEMA app TO aac_runtime;
