-- One row marks each completed cutover, including records with no previous decisions.
CREATE TABLE valuation_review_records (
    record_id text PRIMARY KEY REFERENCES valuation_records(record_id),
    source_issues jsonb NOT NULL CHECK (jsonb_typeof(source_issues) = 'object'),
    source_security text,
    source_kind text NOT NULL
);

CREATE TABLE valuation_review_revisions (
    record_id text NOT NULL REFERENCES valuation_review_records(record_id),
    revision integer NOT NULL CHECK (revision >= 0),
    document jsonb NOT NULL CHECK (jsonb_typeof(document) = 'object'
        AND document ?& ARRAY['record_id', 'revision', 'stages']
        AND jsonb_typeof(document->'stages') = 'object'
        AND document->>'record_id' = record_id AND (document->>'revision')::integer = revision),
    PRIMARY KEY (record_id, revision)
);

-- Exact source bytes preserve fingerprints and the representation a worker receives.
-- A baseline is the validated evidence selected for this record at cutover.
CREATE TABLE valuation_stage_documents (
    record_id text NOT NULL REFERENCES valuation_review_records(record_id),
    stage_id text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('baseline_input', 'baseline_output', 'request', 'input', 'output')),
    relative_path text NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    document jsonb NOT NULL CHECK (jsonb_typeof(document) = 'object'),
    source_bytes bytea NOT NULL,
    PRIMARY KEY (record_id, stage_id, kind, relative_path),
    CHECK (encode(sha256(source_bytes), 'hex') = sha256),
    CHECK (convert_from(source_bytes, 'UTF8')::jsonb = document)
);
CREATE UNIQUE INDEX valuation_stage_baselines ON valuation_stage_documents(record_id, stage_id, kind)
    WHERE kind IN ('baseline_input', 'baseline_output');
CREATE INDEX valuation_stage_paths ON valuation_stage_documents(record_id, relative_path);

CREATE TABLE valuation_run_requests (
    record_id text PRIMARY KEY CHECK (record_id ~ '^[0-9a-f]{24}$'),
    relative_path text UNIQUE NOT NULL,
    document jsonb NOT NULL CHECK (jsonb_typeof(document) = 'object'
        AND document ?& ARRAY['service','run_id','as_of','inputs'] AND document->>'service' = 'orchestrator'),
    source_bytes bytea NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$' AND encode(sha256(source_bytes), 'hex') = sha256),
    CHECK (convert_from(source_bytes, 'UTF8')::jsonb = document)
);
