-- Preserve how many otherwise eligible keywords could not be sent to an AI provider.
ALTER TABLE dataset_snapshots
    ADD COLUMN policy_restricted_keyword_count INTEGER NOT NULL DEFAULT 0;
