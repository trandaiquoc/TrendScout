# Bing and YouTube Production Fetch Repair — 2026-11-30

## Status

The Backend/Frontend repair commit `5512e36d94f06ae6fb99c487abe0fe51f0207873` and UI follow-up commit `884cf2072792b95d0eb9aa514562f04582543fc5` are deployed READY to Production. One controlled Bing Fetch and one controlled YouTube Fetch have completed. YouTube returned and persisted 50 video records in one `search.list` call; the run is partial because the configured one-page cap stopped pagination. Bing made one provider request and returned `UPSTREAM_TIMEOUT`, so it delivered one stale cached record and did not verify a fresh result. No retry was sent. Read-only Social verification now confirms all 50 retained videos and completes G6; the overall MVP score is **72/100**. Bing remains an operational issue outside the fixed MVP scoring gates.

The owner reported that the Production backend environment was repaired. An earlier GET `/api/v1/capabilities` returned 503, and the corresponding Vercel runtime log recorded `PostgresConnectionError` in `sin1`; that historical failure was a database connection issue, not evidence of a missing provider key or exhausted provider quota. The post-repair Production capability read for this acceptance returned HTTP 200. This confirms that the read path worked at that time, not sustained availability.

## Root causes addressed

- The Fetch route could append Google Search to a Bing-only request when its preflight candidate lookup returned false. That could turn Bing verification into unrequested Google discovery.
- PostgreSQL Google candidate read failures could be converted to an empty candidate list, obscuring a storage outage as missing evidence.
- The frontend did not recognize `APPROVED_FOR_VERCEL_POSTGRES_RUNTIME` for YouTube defaults and did not filter a source explicitly marked operationally blocked.
- The source catalog's formal `production_readiness` was the only readiness field shown beside current operation status, while provider quota status was not shown consistently on the source card.

## Changes

- Bing requests now retain exactly the selected source IDs. Missing or ineligible retained Google candidates produce `NO_ELIGIBLE_GOOGLE_CANDIDATES`; an unavailable PostgreSQL candidate read produces `GOOGLE_CANDIDATE_STORE_UNAVAILABLE`. Both outcomes report zero Bing provider requests.
- The PostgreSQL Bing candidate loader propagates read failures to the handler rather than silently converting them to an empty successful read. The unused route-level candidate probe was removed.
- Capabilities now distinguish runtime operational availability from the unchanged formal catalog `production_readiness`. Bing and YouTube provider quota remain `UNKNOWN` unless actual provider evidence changes that state; internal budgets remain separate.
- Frontend source selection and defaults recognize the PostgreSQL YouTube approval, exclude blocked or unapproved YouTube, submit the effective selected source list, and display operational and provider quota statuses in VI/EN.

## Local verification

- Backend: `Backend/.venv/Scripts/python.exe -m pytest -q tests/test_bing_handler.py tests/test_vercel_shared_live_fetch.py` — **78 passed, 69 subtests passed**.
- Ruff: focused checks for the six changed Python modules/tests — **passed**.
- Python compileall: focused changed Python modules/tests — **passed**.
- Frontend: `node --test tests/fetch-source-defaults.test.mjs tests/fetch-source-selection.test.mjs` — **41 passed**.
- After the query-first evidence-panel adjustment: focused Fetch/progress/defaults/selection/Run History coverage tests — **57 passed**; JavaScript syntax and `git diff --check` — **passed**.
- JavaScript syntax checks for `app.js`, capabilities and both locale modules — **passed**.
- `git diff --check` — **passed**.

These checks use local tests and fixtures. They do not verify Production connectivity, provider credentials, internal admission state, or persisted Production evidence.

## Production acceptance evidence — 2026-11-30

- Deployment `dpl_3aTuXPxvJDA4TA4K4E23adyZiQKE` is READY on `trend-scout-mu.vercel.app`, built from `5512e36d94f06ae6fb99c487abe0fe51f0207873`.
- UI follow-up deployment `dpl_8WDxhqTqHDvMFMYURgrvH7UAnZyJ` is READY on the same primary alias, built from `884cf2072792b95d0eb9aa514562f04582543fc5`; `HEAD` and `origin/main` matched this SHA after `git fetch origin`.
- In the existing authenticated Chrome tab, `/api/v1/capabilities` returned HTTP 200 with `fetchEnabled=true`, `fetchBlockReason=null`, and both Bing and YouTube operationally `AVAILABLE`. Provider quota remained `UNKNOWN`; it was not treated as exhausted or unlimited. YouTube showed PostgreSQL-on-Vercel approval, configured server key, approved policy version `d6-youtube-v2`, and keyword extraction/derived metrics disabled.
- PostgreSQL-backed Google candidate read returned 858 eligible LIVE records before Bing. No Google discovery, Wikimedia, AI, or Algorithms Fetch was submitted in this acceptance.

### Bing

- The browser sent a single Bing-only request (`sources=["bing_web_serp"]`, HTTP 202). An idempotent continuation reused the same Fetch key; it was not a second provider call.
- Terminal Fetch `7dbdf8de9d018c59e87006f7df70c48a` was PARTIAL. Coverage reports `provider_request_count=1`, `refresh_attempt_status=FAILED`, `error_code=UPSTREAM_TIMEOUT`, `delivery_state=STALE_CACHE`, one cached record received, zero keywords saved, and one rejected record. Collection processing completed.
- Run History showed the same one-record/one-rejected outcome. The response did not expose an upstream HTTP status, so none is inferred. No retry was sent.

### YouTube

- The browser sent one YouTube-only request (`sources=["youtube_video_search"]`, HTTP 202) with `X-YouTube-Policy-Version: d6-youtube-v2`. The idempotent continuation reused the same request key and was not a second provider call.
- Fetch `f19f392f5de037fe8793518dbe30c850` completed PARTIAL. Its persisted source manifest reports one `search.list` request, 50 provider-returned and retained video records, zero rejected and zero omitted records, `data_mode=LIVE`, `delivery_state=FRESH`, and 0 keywords saved. Collection processing completed. Run History detail returned HTTP 200 and displayed the same 50/0/0 counts, query `food beverage cooking trends`, scope US, language `en-US`, and observation time 2026-11-30 06:18:46 UTC.
- `PAGE_CAP_REACHED` and `next_page_available=true` explain the partial result. No next-page request or automatic retry was made. The submitted Fetch and status read used the already accepted policy version; one earlier read-only status probe without that required header returned 428, and a corrected read with `d6-youtube-v2` returned 200.

### Keyword UI and YouTube policy constraint

The Owner's screenshot showed raw video titles and descriptions directly after Fetch. The user requested a keyword-oriented result. The Production Fetch currently has only the planned query phrase, not keywords extracted from returned video metadata. Current official YouTube documentation limits `search.list` `maxResults` to 50 per page and uses `nextPageToken` for another page; each additional page is another provider request. See [Search: list](https://developers.google.com/youtube/data/reference/rest/v3/search/list) and [Pagination](https://developers.google.com/youtube/data/guides/implementation/pagination), checked 2026-11-30.

The official [YouTube API Services Developer Policies](https://developers.google.com/youtube/terms/developer-policies) restrict creating derived data/metrics from API Data unless the developer meets the applicable audit/approval conditions. No such approval was verified in this task. The UI therefore does not derive terms from video titles. The focused UI follow-up places the exact submitted query and accepted/rejected counts first, and puts attributed video evidence in a collapsed disclosure. After deployment, the Production page loaded `/app.js` and `/phoenix.css` successfully; the served script contains the query-first label, the non-extraction notice, and the collapsed `<details>` renderer. No Fetch was replayed to regenerate the panel.

Production UI checks on the existing authenticated tab covered VI/light and EN/dark toggles, plus 390×844 mobile emulation in both themes. Dashboard and Source Center GETs returned 200, the mobile viewport had no horizontal overflow, Console had no errors/warnings, and the final page was restored to `/trends`, VI/light, desktop. These were read-only UI checks after the one controlled Fetch per source.

The Run History page showed no raw enum or unlocalized source status. The initial missing-header 428 is explained above; no provider request was associated with it. YouTube keyword analysis is deferred at the Owner's request.

## Follow-up verification — 2026-11-30

Read-only `/api/v1/social/bootstrap` returned 50 unique retained LIVE videos. Production Social rendered 30 on page 1 and 20 on page 2 with original YouTube links, channel/title/published metadata, collection time and retention expiry. Every record's `collected_at` was `2026-11-30T06:18:46.629431Z`, matching the Fetch observation; no YouTube request, AI call or keyword derivation occurred. One page-2 read briefly returned 503; subsequent API and UI reads returned 200 and rendered all 20 remaining cards. On READY deployment `dpl_GmRpAZuDHsYo2ZeBY9RNdB9XZPTZ` (`c3d06f2`), the second page shows `Creed Food & Drink Trends 2027` without a literal HTML entity. The deployed UI includes the entity decoder and continues to render through `textContent`; Console has no errors or warnings.

The Bing run's Vercel log records a completed HTTP 202 Fetch request (52.4 s total), a 32.1 s source handler, and one provider request. The saved run omitted the transport diagnostic, so the exact connect/read/provider-response phase cannot be recovered. The explicit 15 s HTTP bound is shorter than the existing 30 s reserved attempt, 75 s source deadline and 120 s Vercel function ceiling; local code now uses a 25 s total/22 s read cap and emits sanitized phase/status/byte diagnostics. Backend focused tests pass (38 tests, 18 subtests); Ruff and compileall pass. Production capabilities showed two internal daily Bing slots remaining but provider-account quota `UNKNOWN`; no additional Bing LIVE request was sent.

### Revalidation after the CACHE_ONLY UI deployment

On 2026-11-30, `Backend/tests/test_bing_handler.py` passed (15 tests), and `Backend/tests/test_d5_live_gateway.py Backend/tests/test_serpapi_offline.py` passed (46 tests, 24 subtests). This reconfirms the current handler's 25-second total timeout and gateway failure-diagnostic coverage using offline tests. It does not establish a fresh Production response or a cause for the earlier upstream timeout. Production quota remains `UNKNOWN`; no extra LIVE request was made under the no-cost guardrail. No change to the Bing acceptance status or MVP score.
