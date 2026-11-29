ALTER TABLE research_records
    ADD COLUMN product_idea_id TEXT,
    ADD COLUMN collection_ids JSONB NOT NULL DEFAULT '[]'::jsonb;
