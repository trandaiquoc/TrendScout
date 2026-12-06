# YouTube API Data deletion — retired implementation note

Status: the YouTube Data API video-search adapter and its SQLite retention path are retired from the TrendScout target architecture. This document records the scope change; its historical operational steps must not be used against the current PostgreSQL runtime.

The retained owner policy review at [`evidence/youtube-audit/POLICY_REVIEW_AND_OWNER_DECISIONS.md`](evidence/youtube-audit/POLICY_REVIEW_AND_OWNER_DECISIONS.md) remains an audit record for the retired YouTube Data API integration. It is not approval to transfer Google Trends or YouTube Search Trends evidence to AI.

Any later YouTube Search Trends integration must document its own provider, data rights, transfer policy, PostgreSQL retention mapping, deletion behavior, and acceptance evidence before enabling Fetch. Current general retention remains seven days after collection; keep observation time separate from collection and provider freshness.
