-- Track when a keyword first enters the durable catalog going forward.
-- Existing rows remain untracked because their first saved time is unknown.
CREATE TABLE keyword_first_saved (
    keyword_id TEXT PRIMARY KEY REFERENCES keywords(id) ON DELETE CASCADE,
    first_saved_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX keyword_first_saved_recent ON keyword_first_saved (first_saved_at DESC, keyword_id);
