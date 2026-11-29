CREATE TABLE product_niches (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    consumer_segment TEXT NOT NULL DEFAULT '',
    keyword_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    collection_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE UNIQUE INDEX product_niches_name ON product_niches(lower(name));
CREATE INDEX product_niches_updated ON product_niches(updated_at DESC, id);
