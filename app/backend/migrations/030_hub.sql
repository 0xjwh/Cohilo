CREATE TABLE hub_revisions (
    hub_id text NOT NULL CHECK (hub_id ~ '^ih_[a-f0-9]{24}$'),
    revision integer NOT NULL CHECK (revision > 0),
    document jsonb NOT NULL,
    PRIMARY KEY (hub_id, revision),
    CHECK (document->>'id' = hub_id AND (document->>'revision')::integer = revision)
);
