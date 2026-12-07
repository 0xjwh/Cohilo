CREATE TABLE workspace_setup (
    step text PRIMARY KEY,
    completed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
