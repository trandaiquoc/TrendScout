CREATE TABLE watchlist_entries (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('KEYWORD','COLLECTION','NICHE','PRODUCT_OPPORTUNITY')),
    entity_id TEXT NOT NULL,
    label TEXT NOT NULL,
    baseline JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL,
    UNIQUE (entity_type, entity_id)
);

CREATE INDEX watchlist_entries_created ON watchlist_entries(created_at DESC, id);
