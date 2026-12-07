CREATE TABLE portfolio_snapshots (
    snapshot_id text PRIMARY KEY,
    workbook_sha256 text NOT NULL,
    payload jsonb NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX portfolio_snapshots_workbook ON portfolio_snapshots (workbook_sha256);

CREATE TABLE portfolio_current (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    snapshot_id text NOT NULL REFERENCES portfolio_snapshots (snapshot_id)
);

CREATE TABLE portfolio_drafts (
    workbook_sha256 text NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    payload jsonb NOT NULL,
    saved_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workbook_sha256, revision)
);
