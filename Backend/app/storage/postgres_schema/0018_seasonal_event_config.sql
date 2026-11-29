CREATE TABLE seasonal_event_config (
    id TEXT PRIMARY KEY,
    production_lead_days INTEGER NOT NULL DEFAULT 0 CHECK (production_lead_days BETWEEN 0 AND 730),
    shipping_lead_days INTEGER NOT NULL DEFAULT 0 CHECK (shipping_lead_days BETWEEN 0 AND 730),
    keyword_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    collection_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    product_idea_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    industry_labels JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL
);
