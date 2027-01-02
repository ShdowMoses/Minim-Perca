-- Hanya untuk cluster kosong yang dibuat oleh run_local.py.
do $$ begin
    if current_database() <> 'mp_local_test' then raise exception 'LOCAL ONLY'; end if;
end $$;
create role anon;
create role authenticated;
create role service_role bypassrls;
create schema auth;
create table auth.users (id uuid primary key);
create role migrator createrole bypassrls;
grant create on database mp_local_test to migrator;
grant create on schema public to migrator;
grant usage on schema auth to migrator;
grant references on auth.users to migrator;
create role test_api login noinherit;
create role test_jobs login noinherit;
create role test_operator login noinherit;
create role test_bad login noinherit bypassrls;
create role test_mixed login noinherit;
set role migrator;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
