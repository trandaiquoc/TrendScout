# T10 — Configured Workspace and Collection ZIP Transfer

**Status:** `PASS` — all owner-requested acceptance checks recorded below passed.
**Date:** 2026-12-15
**Checkpoint base:** `cb90ac223f3b2b2e84d9552bd9c4d9ecee3bff2b`
**Scope:** Finish T10 only. Preserve the configured local workspace, replace Collection folder picking with the existing ZIP Import/Export contract, and complete repeated-import, atomic-delete and Chrome-restart acceptance.

## Implementation

- Retained the configured local backend filesystem bridge and existing workspace storage contract. The configured Target path was not changed and no filesystem access scope was added.
- Removed the separate Collection source-folder picker panel. Collection transfer now uses the existing compact top-bar Import and Export controls. The export format selector includes **ZIP bộ sưu tập**; it exports the selected Collection and related memberships, keywords, observations/evidence, algorithm lineage, fetch runs, snapshots, accepted proposals and Collection reports in the existing ZIP backup format.
- Collection ZIP import uses the existing ZIP parser, record import, commit and readback path. No new storage format or import engine was added. Re-import preserves identical records and rejects identity conflicts instead of overwriting them.
- Added focused coverage for Collection ZIP closure/idempotency and interrupted Collection deletion/retry.

## Acceptance evidence

| Check | Result | Evidence |
|---|---|---|
| Settings path persists; app reload, backend restart and isolated context reopen the workspace | PASS | Reuse prior CDP evidence from checkpoint `cb90ac2`; workspace ID `c96bc9af2bf6465aa06587c183bb7859`. No repeated picker or workspace switch. |
| Chrome process restart | PASS | Closed and reopened the dedicated `TrendScout-CDP-9223` test profile. CDP returned a new browser session and the Collections page auto-opened the configured Target. Workspace ID and selected Collection remained the same; 5 Collections, 296 memberships, 313 keywords and 313 source observations loaded without a picker. |
| Re-import the same Collection from a ZIP | PASS | Exported `T10 import · Google synthetic` from the existing synthetic SourceWorkspace using the existing ZIP exporter: 758 records. Imported through the main Import control against the configured Target filesystem. Result: 0 added, 758 unchanged. All 940 pre-existing Target records remained identical on readback; no records were missing or modified, Collection count remained 5, membership count remained 296, and no duplicate membership pairs appeared. This also confirms no unrelated record was overwritten. |
| Atomic delete interruption and retry | PASS | On the real synthetic Target filesystem, injected one 503 for the commit-marker `PUT` while deleting a temporary Collection linked to a keyword, evidence and report. The committed generation ID stayed unchanged; Collection, membership and report remained visible; keyword and source evidence remained intact. The UI reported 2 uncommitted generations (the pre-existing `6ff947abcb944f3799a4ae4748da64ad` and the new injected interruption `0b817da036d141a59f240407b1fdeae2`). Retrying committed successfully, removed the Collection/membership/report, and preserved the keyword and source evidence. Both uncommitted generations remain retained and reported. |
| Collection ZIP Import/Export UX on the configured filesystem | PASS | On `/collections`, selected **ZIP bộ sưu tập** and clicked the existing top-bar Export button. The UI produced a ZIP named for the Target Collection; the existing ZIP parser read back the selected Collection, memberships and keyword records (6 total). The Import button was verified to open the file input; the synthetic Source ZIP was supplied to that same input handler and parsed/committed on the real Target. The export link was intercepted in-page, so no download file or native picker was opened. |
| Existing Target workspace identity and data | PASS | Filesystem readback after all acceptance: path `data/T10-SYNTHETIC-2026-12-15/TargetWorkspace`, workspace ID `c96bc9af2bf6465aa06587c183bb7859`, head `a061647320b1410e8638ac574c96bed4`, 15 commit markers, 940 visible records, index SHA-256 `e50f66effd6fbd00c5fa8bccdb7e14c699a22d6a96fc88edeafd633d9044d6d3`. No Target or Source workspace was recreated. |
| Existing Collection/storage contracts | PASS | Reused the prior 44/44 focused frontend and 20 backend tests + 46 subtests. New affected frontend suites passed 28/28, including Collection ZIP readback/idempotency, conflict protection, membership/evidence preservation and commit-marker interruption/retry. No unrelated acceptance suite was rerun. |
| Main workspace UI | PASS | CDP inspection after app reload/restart showed the two compact Import/Export actions, the Collection ZIP option and no Collection source-folder picker panel. Import and Export remained on the configured workspace. |

## Verification run

- Focused frontend tests after the implementation change: `workspace-transfer.test.mjs` and `workspace-collections.test.mjs` — **28/28 passed**.
- Reused prior checkpoint evidence without rerunning unaffected suites: frontend storage/Collections/transfer **44/44**; backend local-workspace/security/UI **20 tests + 46 subtests**.
- JavaScript syntax checks and `git diff --check` passed.
- CDP `127.0.0.1:9223`: exercised ZIP import/export and injected/retried delete against the existing configured Target; restarted the dedicated Chrome test profile and confirmed configured-workspace auto-open.

## Data and limitations

- All temporary ZIP and probe files were created under `data/test/`; the two files created for this acceptance were removed after readback. The existing synthetic workspaces remain in place.
- The pre-existing and injected uncommitted generations remain in Target. They were not deleted to conceal recovery state.
- No LIVE/T07 data was accessed or changed. `Documents/DEMO_ACCEPTANCE.md` remains owner-modified and untouched.
- No branch was pushed and no deployment was made. No T11/T12 work was started.
