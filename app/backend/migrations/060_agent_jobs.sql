-- The database owns job delivery, leases and results independently of a browser
-- session or worker process. Financial artifact files remain a compatibility view.
CREATE TABLE agent_jobs (
    job_id text PRIMARY KEY,
    feature text NOT NULL DEFAULT 'valuation',
    record_id text NOT NULL,
    stage text NOT NULL,
    request jsonb NOT NULL CHECK (jsonb_typeof(request) = 'object'),
    request_hash text NOT NULL CHECK (request_hash ~ '^[a-f0-9]{64}$'),
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'timed_out', 'cancelled')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    queue_expires_at timestamptz NOT NULL,
    attempt_id uuid,
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    finished_at timestamptz,
    result jsonb CHECK (result IS NULL OR jsonb_typeof(result) = 'object'),
    result_digest text CHECK (result_digest IS NULL OR result_digest ~ '^[a-f0-9]{64}$'),
    error text,
    CHECK ((status = 'succeeded') = (result IS NOT NULL AND result_digest IS NOT NULL)),
    CHECK (status <> 'running' OR attempt_id IS NOT NULL)
);
CREATE INDEX agent_jobs_record ON agent_jobs (feature, record_id, created_at, job_id);
CREATE INDEX agent_jobs_queue ON agent_jobs (feature, created_at, job_id) WHERE status = 'queued';
CREATE INDEX agent_jobs_expiry ON agent_jobs (queue_expires_at) WHERE status IN ('queued', 'running');
CREATE UNIQUE INDEX agent_jobs_one_active_stage ON agent_jobs (feature, record_id, stage)
    WHERE status IN ('queued', 'running');

CREATE TABLE agent_job_attempts (
    attempt_id uuid PRIMARY KEY,
    job_id text NOT NULL REFERENCES agent_jobs(job_id),
    ordinal integer NOT NULL CHECK (ordinal > 0),
    worker_id text NOT NULL,
    token_hash text NOT NULL CHECK (token_hash ~ '^[a-f0-9]{64}$'),
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'timed_out', 'cancelled')),
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    heartbeat_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    lease_expires_at timestamptz NOT NULL,
    deadline timestamptz NOT NULL,
    finished_at timestamptz,
    progress text,
    result_digest text CHECK (result_digest IS NULL OR result_digest ~ '^[a-f0-9]{64}$'),
    error text,
    UNIQUE (job_id, ordinal),
    UNIQUE (job_id, attempt_id),
    CHECK (lease_expires_at <= deadline)
);
ALTER TABLE agent_jobs ADD CONSTRAINT agent_jobs_current_attempt
    FOREIGN KEY (job_id, attempt_id) REFERENCES agent_job_attempts (job_id, attempt_id);
