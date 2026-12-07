-- The index is rebuilt from validated run artifacts. Reports and evidence keep
-- their original relative paths on the financial artifact volume.
CREATE TABLE valuation_records (
    record_id text PRIMARY KEY CHECK (record_id ~ '^[a-f0-9]{24}$'),
    document jsonb NOT NULL CHECK (document->>'id' = record_id)
);

CREATE TABLE valuation_settings (
    name text PRIMARY KEY,
    value text NOT NULL
);

CREATE TABLE valuation_dispatches (
    record_id text PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('sending', 'submitted', 'uncertain', 'ready'))
);

CREATE TABLE valuation_messages (
    record_id text NOT NULL,
    position integer NOT NULL CHECK (position >= 0),
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL,
    PRIMARY KEY (record_id, position)
);

CREATE TABLE valuation_hub_links (
    record_id text NOT NULL REFERENCES valuation_records(record_id),
    hub_id text NOT NULL,
    revision integer NOT NULL,
    linked_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    bundle jsonb NOT NULL,
    PRIMARY KEY (record_id, hub_id, revision),
    FOREIGN KEY (hub_id, revision) REFERENCES hub_revisions(hub_id, revision),
    CHECK (bundle->>'schema_version' = '4.0' AND bundle->>'count' = '1'
           AND bundle #>> '{items,0,id}' = hub_id
           AND (bundle #>> '{items,0,revision}')::integer = revision)
);
