# Prisma Postgres Fresh Start — handoff

**Date:** 2026-12-04
**Repository baseline:** `47f72b9`
**Status:** Local Prisma cutover and two live source collections verified; Production deployment was not changed. Demo acceptance remains partial because Bing timed out, Google emergence lacked a compatible baseline, and Local/Production database identity could not be compared without exposing integration-managed values.

## Prisma configuration contract

The application now resolves provider variables centrally in
`Backend/app/storage/postgres_config.py` and retains the existing internal
contract consumed by the rest of the Python/Psycopg runtime:

| Internal role | Prisma Postgres / Vercel | Legacy TrendScout / Neon |
| --- | --- | --- |
| Runtime pooled connection | `DATABASE_URL_POOLED` | `DATABASE_URL` |
| Direct migration/admin connection | `DATABASE_URL` (or the equivalent direct `POSTGRES_URL` / `PRISMA_DATABASE_URL`) | `DATABASE_URL_UNPOOLED` |

The resolver returns pooled as internal `DATABASE_URL` and direct as internal
`DATABASE_URL_UNPOOLED`. It does not change integration-managed variables,
print connection strings, or use Prisma ORM. Process variables override the
matching root `.env` entries. The resolver rejects a direct URL in the pooled
role, a pooled URL in the direct role, incompatible endpoints, and disagreeing
direct aliases. Recognized Prisma endpoints are `pooled.db.prisma.io` and
`db.prisma.io`; the legacy `-pooler` host pairing remains supported.

On this machine the root `.env` contained `DATABASE_URL_POOLED` and
`PRISMA_DATABASE_URL`, resolving respectively to the Prisma pooled and direct
hosts. A current shell recheck found no database process overrides; the actual
backend process environment was not dumped. The Vercel read-only connector
confirmed that the `trend-scout` Production environment contains all four variables
(`DATABASE_URL`, `DATABASE_URL_POOLED`, `POSTGRES_URL`,
`PRISMA_DATABASE_URL`), each marked sensitive. Values were not decrypted. The
test verified their four-name mapping without changing any value.

## Database identity and Prisma compatibility

Both local endpoints connected successfully on 2026-12-04:

- TLS was active on both client connections; Psycopg used `sslmode=verify-full`
  with the `certifi` root bundle.
- `verify_same_database` matched the PostgreSQL system identifier and database
  across pooled and direct endpoints. This role also had access to
  `pg_control_system()`; the restricted-permission fallback is covered by a
  regression fixture and compares provider endpoint pairing plus database
  identity from `pg_database`.
- PostgreSQL reported version 17.2. JSONB extraction/building, transaction
  commit behavior, transaction-scoped `pg_advisory_xact_lock`, and the pooled
  connection path succeeded.
- Schema `USAGE` and `CREATE` privileges were true. The direct endpoint created
  the schema and applied every migration.
- The process pool reused pooled connections with `max_size=4`, `min_size=0`,
  30-second idle expiry and a 10-second acquire/connect timeout. Direct
  connections are opened only for explicit migration/admin work and are closed
  after use. TLS validation is not disabled for Prisma.

## Migration and Fresh Start state

`python -m scripts.postgres_migrate schema --schema trendscout` applied
migrations **1–21** successfully through the direct Prisma endpoint. The final
ledger matched the bundled migration checksums. No Neon backup or historical
data was imported, and no second runtime database was created.

The local PostgreSQL runtime initialized four source metadata rows and the
operational coordination state. After the authorized fresh-start LIVE
collections, read-only inspection showed:

- migrations: 21 of 21 verified;
- source metadata: 4 rows;
- keyword rows: 1,420 (488 Google SERP and 932 Wikimedia Pageviews);
- source evidence rows: 1,548 (488 Google, 1,000 Wikimedia Pageviews, 10
  Wikimedia entity context and 50 YouTube videos);
- evidence-to-keyword links: 1,430;
- dataset snapshots: 2, both marked `PARTIAL`;
- Fetch jobs: 1 `COMPLETED` with a partial source manifest and 1
  `MODEL_UNAVAILABLE` because AI classification was explicitly deferred;
- coordination fields/entries: 10 / 5;
- coordination source checkpoints: 4; AI jobs: 0;
- database size: 30,772,371 bytes (about 29.3 MiB, including PostgreSQL
  system relations).

AI and external-provider usage counters remain unknown/uninitialized where no
provider evidence exists. No quota was reset or fabricated.

## Local runtime and AI configuration

The local Prisma runtime started on loopback at `http://127.0.0.1:8766` and was
left running. `GET /api/v1/runtime` reported:

- system `AVAILABLE`, profile `local`, mode `live`;
- storage `POSTGRESQL / AVAILABLE`, with 1,420 keyword records;
- AI `CONFIGURED`, GroqCloud primary and Cloudflare Workers AI fallback;
- AI data profile `PUBLIC_DATA`;
- Wikimedia Pageviews present in both the AI eligible-source and transfer
  approval lists.

The runtime capability reports operational state `VERIFIED`, Fetch enabled,
and Wikimedia enabled for the current operation. AI configuration is GroqCloud
primary with Cloudflare Workers AI fallback and the `PUBLIC_DATA` profile;
Wikimedia Pageviews is in the AI transfer allowlist. The collections were run
with `--defer-ai-classification`: no AI jobs were created or assigned and
neither Groq nor Cloudflare inference was called. Persisted classification
rows are deterministic context/rule outcomes or `UNKNOWN` for insufficient
evidence (1,338 `UNKNOWN`, 79 `CLASSIFIED`, 3 `AMBIGUOUS`); these are not LLM
classifications. Configuration does not prove the AI credentials work.

The first authorized Fetch collected 488 Google candidates using three
SerpApi requests and attempted Bing, Wikimedia and YouTube in the same job.
The worker continued beyond its 10-minute deadline while reserving 14 Bing
request units; it ended `PARTIAL` with Bing `FETCH_DEADLINE_EXCEEDED` and did
not reach the remaining sources. The Google observation had no compatible
baseline, so the algorithm returned `NO_VALID_OBSERVATIONS`. No second Google
or Bing request was made. A separate Fetch limited to Wikimedia and YouTube
then succeeded: Wikimedia returned 1,000 provider rows (932 retained keywords)
and one approved YouTube `search.list` call returned 50 video records.
YouTube keyword extraction and derived metrics remain disabled. AI handoff
was deliberately deferred, leaving that snapshot `PARTIAL` /
`MODEL_UNAVAILABLE`.

## Regression results

Focused local regression command covering configuration/identity, connection,
runtime, migration and atomic state:

```text
32 passed, 4 skipped, 1 warning
```

The focused PostgreSQL runtime composition suite reported:

```text
9 passed, 4 skipped, 11 subtests passed, 1 warning
```

Skipped tests require a separately configured `TRENDSCOUT_TEST_POSTGRES_URL`.
In addition, an isolated temporary schema on the actual Prisma database was
created, migrated, used for a 50-job checkpoint write/update/read, checksum
verified, and dropped. All 50 updated checkpoints read back correctly. The
temporary schema was removed; the `trendscout` schema was not dropped.

The payload-reference and retention integration test was also run against a
separate temporary schema on Prisma: **1 passed**. It exercised create/update/
remove of state references, expired-payload cleanup, and readback; the test
schema was dropped afterward.

After the live run, focused policy-migration regressions reported **2 passed**,
the loopback checkpoint-recovery guard reported **1 passed**, bounded source-
evidence persistence reported **4 passed, 15 deselected** against an isolated
Prisma schema, and Ruff reported **all checks passed** for the changed Python
modules and tests.

The single warning is the existing Starlette/httpx TestClient deprecation.
No full regression suite was run against Prisma Free.

## SQL operation risk and measured change

Prisma's published Free allowance is **200,000 SQL operations per month** and
2 GB storage. Prisma defines one SQL statement as one operation; this includes
`BEGIN`/`COMMIT`, setup statements such as `set_config`, and failed SQL. Opening
a connection is free. The published FAQ and Free-plan pages were checked on
2026-12-04: [FAQ / operation definition](https://www.prisma.io/docs/postgres/faq),
[Free plan](https://www.prisma.io/postgres/free-postgresql-hosting),
[pricing](https://www.prisma.io/pricing?view=full).

`PostgresAtomicStateStore` previously issued one SQL statement for each changed
field, state-map entry, checkpoint, and removed row. It now batches deletes and
upserts with parameterized `UNNEST` statements, and reconciles payload
references in one SQL statement. Unchanged fields, entries and checkpoints
remain untouched. The isolated 50-checkpoint update used **4 explicit SQL
statements** (3 transaction/state setup statements plus one checkpoint batch),
versus **54** using the previous row-by-row path (3 setup, 50 checkpoint
upserts and one payload-reference cleanup): **50 fewer explicit statements,
a 92.6% reduction**. Transaction framing is additional and equal in both
paths. The separate read fixture used 3 explicit statements, including one
full-scope `UNION ALL` JSONB read.

A separate source-lineage fixture compared the old row-wise statement count
with the batched writer: 100 rows `303 -> 6` (98.02% fewer), 1,000 rows
`3,004 -> 10` (99.67%), 3,000 rows `9,008 -> 26` (99.71%), and 5,000 rows
`15,012 -> 42` (99.72%). These isolated fixture counts are not Prisma billing
meter readings or database latency benchmarks.

Remaining usage risks to watch before enabling large Fetch/classification:

- A coordination read still materializes the selected scope's JSONB fields,
  entries and checkpoints. It is one query, not a full-table rewrite, and state
  remains bounded by the existing 8 MB validation limit; read payload/CPU grows
  with that scope.
- PostgreSQL collection writes use bounded 500-row chunks and several
  `executemany` paths. Chunking bounds memory and round trips, but each SQL
  statement still counts individually at Prisma's proxy; large datasets can
  therefore consume many operations even when Python calls `executemany`.
- The default PostgreSQL dashboard bootstrap currently fans out analytics,
  keyword and new-keyword reads when no request-scoped dashboard projection is
  supplied. Each reader uses a pooled transaction and setup statements. The
  empty local bootstrap returned HTTP 200 in about 1.0 second; this is not a
  production latency or operation-count benchmark.
- Fetch and Collections status polling is idle-free, but while jobs are active
  it repeatedly reads status (normally about once per second, with retry
  backoff and an existing finite poll budget). Do not leave a job running
  unnecessarily; no arbitrary new cap was added.
- Warm processes reuse a bounded pool; each Vercel isolate can own its own
  pool. Prisma guidance recommends the pooled URL for application traffic and
  the direct URL for migrations. Prisma's documentation currently disagrees on
  Free connection ceilings: its Free-hosting page says 10 pooled and 10 direct
  connections, while its pooling page lists 500 pooled and 45 direct. These
  pages were checked on 2026-12-04: [Free hosting](https://www.prisma.io/postgres/free-postgresql-hosting),
  [connection pooling](https://www.prisma.io/docs/postgres/database/connection-pooling).
  The actual monthly operations and storage limits were confirmed in Prisma
  Console. The conflicting published connection-ceiling figures remain
  unresolved; the account's effective connection ceiling was not shown on the
  Usage page.

The owner-provided comparison baselines remain: Neon network transfer 6.71 GB
against 5 GB, database storage 129.43 MB; Vercel Fluid Active CPU 2h12m of 4h
and 13K of 1M function invocations. These are historical dashboard values from
the request context, not re-measured in this work. Prisma database storage is
currently about 29.3 MiB. Prisma Console's detailed current-period Usage page
was checked read-only on 2026-12-04 after owner sign-in: Free Plan, Dec 1–31,
12,500 / 200,000 Postgres operations (6.25%, 187,500 remaining), 0.02 / 2.00
GiB storage, 0 / 1M compute requests, and $0 current invoice. Project grouping
attributed 100% of the 12,500 operations to `trendscout`. The workspace
dashboard showed 12.5K, while its project card showed 129.2K operations; that
card conflicts with the detailed current-period usage page, so the billing-
period amount above is the recorded measure. The `trendscout` database
dashboard independently reports 12,500 total operations, 51.11 MiB total
egress, 4.19 KiB average response size, and 0% cache utilization. The Usage
page reports 0.02 / 2.00 GiB storage while PostgreSQL reports a database size
of 30,772,371 bytes (~0.029 GiB); the figures are close in scale but do not
reconcile exactly. Usage-page outbound bandwidth is shown as 0.0 GiB, so the
dashboard total-egress number appears to use a different scope or period.
The SerpApi Account API reported 106 of 250 searches used
for the current cycle on 2026-12-04, leaving 144 and renewing 2026-12-11.
Eighty-nine were already used before this run; observed usage rose by 17 during
the run (3 Google and 14 Bing request reservations/attempts). Google and Bing
were not called again. YouTube's project-specific quota ceiling and remaining
quota remain `UNKNOWN`; the one successful `search.list` call does not prove
remaining capacity. Groq and Cloudflare quotas were not queried.

## Vercel readiness and remaining Demo acceptance

The resolver accepts the Prisma Marketplace variable names and routes pooled
application traffic separately from direct migration traffic. Vercel
read-only inspection confirmed that the current Production alias
`trend-scout-mu.vercel.app` is on a READY deployment from baseline commit
`47f72b9` (`dpl_6qtro1CzL1Z5ox8UK29dcqpDFnML`, created 2026-12-03 09:56 UTC).
The four sensitive Prisma integration variables are attached to Production;
Vercel reports they were created at 2026-12-03 16:57 UTC, after this deployment.
Their values were not decrypted, so pooled/direct identity with Local remains
unverified. Read-only GETs to `/api/v1/runtime`, `/api/v1/capabilities`, and
`/health` on the current alias returned the SPA HTML rather than backend API
JSON; the Production dashboard says it cannot connect to PostgreSQL. This
describes the existing baseline deployment, not the un-deployed local changes.
No Production deployment was created in this work.

| Acceptance item | Result |
| --- | --- |
| Pooled/direct connectivity and TLS | PASS |
| Pooled/direct database identity | PASS |
| Full schema migration and permissions | PASS |
| Local PostgreSQL runtime `AVAILABLE` | PASS |
| AI configured, Groq primary, Cloudflare fallback, PUBLIC_DATA, Wikimedia allowlist | PASS (configuration only) |
| Focused regression and isolated atomic-state integrity | PASS |
| SQL-operation risk review and before/after fixture | PASS |
| Vercel Production variable names and scope | PASS (values remain secret) |
| Local/Vercel environment mapping contract | PASS |
| Company-machine `.env` identity | NOT VERIFIED; that machine was not available |
| Local/Production credential and database identity | NOT VERIFIED; integration values remain secret |
| Current Production backend runtime | FAIL: baseline alias returns SPA HTML for backend routes and dashboard reports PostgreSQL disconnected |
| Deployment containing the new resolver | NOT DEPLOYED, as requested |
| Prisma Console plan and current usage | PASS: Free Plan; 12,500 / 200,000 operations, 187,500 remaining; storage 0.02 / 2.00 GiB; current invoice $0 |
| Demo LIVE keyword/evidence dataset | PARTIAL: 1,420 keywords and 1,548 source-evidence rows across two source-scoped snapshots |
| Google trend emergence | NOT ACCEPTED: compatible historical baseline was unavailable; algorithm returned `NO_VALID_OBSERVATIONS` |
| Bing LIVE result | NOT ACCEPTED: worker deadline exceeded after 14 reserved request attempts; no evidence was persisted |
| Wikimedia Pageviews and YouTube collection | PASS for one collection each: 1,000 Pageviews records / 932 retained keywords; 50 YouTube videos / one search request |
| AI classification | DEFERRED by explicit local run flag; no AI jobs or LLM inference, awaiting an owner-authorized classification pass |
| Deterministic classifications | 79 context/rule `CLASSIFIED`, 3 `AMBIGUOUS`, 1,338 `UNKNOWN` for insufficient evidence |
| Provider quota | SerpApi account reports 144 searches remaining for observed cycle; YouTube project ceiling/remaining quota and AI quotas are `UNKNOWN` |
| Groq and Cloudflare credentials | CONFIGURED only; credentials were not displayed and live inference was not tested |

No subscription, Neon deletion, commit, push, or deployment was performed. The task instruction requires a separate owner request before commit or push.
