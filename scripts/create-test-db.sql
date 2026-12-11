-- Creates the isolated database used by backend integration tests.
-- Development only: the fixed password is not a secret (Postgres is bound to 127.0.0.1).
-- Run: docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d postgres' < scripts/create-test-db.sql
SELECT 'CREATE ROLE resolveiq_test LOGIN PASSWORD ''resolveiq_test'''
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'resolveiq_test')\gexec
SELECT 'CREATE DATABASE resolveiq_test OWNER resolveiq_test'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'resolveiq_test')\gexec
-- CREATE EXTENSION vector needs a superuser or a trusted extension; pgvector is not trusted.
\connect resolveiq_test
CREATE EXTENSION IF NOT EXISTS vector;
