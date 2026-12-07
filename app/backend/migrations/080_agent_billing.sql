-- The shared preference applies to later enqueues. Existing jobs retain their original delivery mode.
CREATE TABLE agent_execution_preferences (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    use_api boolean NOT NULL DEFAULT false,
    revision bigint NOT NULL DEFAULT 0 CHECK (revision >= 0)
);
INSERT INTO agent_execution_preferences DEFAULT VALUES;

ALTER TABLE agent_jobs ADD COLUMN billing_mode text NOT NULL DEFAULT 'codex'
    CHECK (billing_mode IN ('codex', 'api'));
