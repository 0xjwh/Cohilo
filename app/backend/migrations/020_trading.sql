CREATE SCHEMA trading;

-- Each revision is a complete immutable journal including settings, analyses and agent evidence.
CREATE TABLE trading.journal_versions (
    revision bigint PRIMARY KEY CHECK (revision > 0),
    body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object' AND (body->>'revision')::bigint = revision)
);
CREATE TABLE trading.chart_evidence (
    hash text PRIMARY KEY CHECK (hash ~ '^[0-9a-f]{64}$'),
    content bytea NOT NULL
);
CREATE TABLE trading.chart_attempts (
    request_key text PRIMARY KEY CHECK (request_key ~ '^[0-9a-f]{64}$'),
    attempt jsonb NOT NULL,
    evidence_hash text REFERENCES trading.chart_evidence(hash)
);
-- Retain source extraction, historical files and cache originals byte-for-byte under their original names.
CREATE TABLE trading.import_files (
    path text PRIMARY KEY,
    hash text NOT NULL,
    content bytea NOT NULL
);
CREATE TABLE trading.legacy_import (
    singleton boolean PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    digest text NOT NULL,
    counts jsonb NOT NULL
);
