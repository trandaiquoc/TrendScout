-- Keep policy-restricted keyword counts with resumable Collection jobs that do not have a Fetch snapshot.
ALTER TABLE fetch_jobs
    ADD COLUMN policy_restricted_keyword_count INTEGER NOT NULL DEFAULT 0;
