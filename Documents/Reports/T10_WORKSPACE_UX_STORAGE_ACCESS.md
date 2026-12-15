# T10 — Configured Workspace UX and Local Storage Access

**Status:** `MANUAL_VERIFICATION_PENDING` — this report does not mark T10 PASS.
**Date:** 2026-12-15
**Scope:** Owner-requested T10 amendment to replace the ordinary Chrome directory-handle flow with machine-local backend filesystem access, and resume only the two outstanding T10 Collection checks after the new access path is available.

## Implementation

- Added a same-origin local backend filesystem bridge. The primary workspace path is saved in the user's private application configuration (`%LOCALAPPDATA%/TrendScout/Workspace/workspace.json` on Windows), outside the repository. The proposed first-use path is `data/Workspace/`; the acceptance run configured the existing synthetic `data/T10-SYNTHETIC-2026-12-15/TargetWorkspace` instead.
- Local storage operations accept relative paths only. The backend resolves them below the configured root, rejects traversal and resolved symlink/junction escapes, bounds file/batch sizes, atomically replaces file contents, and rejects the local filesystem routes when running under Vercel. Existing same-origin loopback/origin checks are applied.
- The browser uses a backend-backed directory/file adapter with the existing `workspace-storage.js` routines. Workspace manifest, ID, generation chain, operation idempotency, commit marker, SHA-256, index, recovery and record format remain the existing contract. Record reads use a bounded batch endpoint for practical performance.
- The workspace manager opens and validates the configured workspace on app load. Settings → Data Storage now contains the path, connection state, workspace identity, save control and validation feedback.
- Removed the large workspace manager and top-of-page replay form. Import/Export remain compact in the top bar; Fetch is on Sources; YouTube CSV date/language inputs are in an import dialog; Algorithm v5 remains in Keyword Detail.
- Source-workspace import still requires an explicit source selection because it is a separate workspace. The picker is invoked only by the import panel's owner-initiated action; it is not opened automatically during ordinary use.

## Acceptance evidence

| Check | Result | Evidence / remaining limit |
|---|---|---|
| Configure path in Settings | PASS | CDP used Settings to save the existing T10 Target path; UI displayed the workspace name and ID. |
| Persist configuration on this machine | PASS | Backend configuration was read after backend restart from the private per-machine settings file. |
| Auto-open after app reload | PASS | Reloaded `/collections` through CDP; workspace ID `c96bc9af2bf6465aa06587c183bb7859` and the existing Collections/keywords loaded without a picker. |
| Auto-open after backend restart | PASS | Restarted local Uvicorn, read the saved path, then reloaded the app. The same workspace ID and 313 keyword records were available. |
| Auto-open without prior Chrome handle state | PASS | Opened a CDP page in a new isolated browser context with no prior IndexedDB/permission state; it loaded the configured workspace and Collections automatically. |
| Auto-open after Chrome process restart | PENDING | Reload and isolated-context checks passed. A full Chrome process restart was not performed in this checkpoint. |
| Workspace identity and data preserved | PASS | Target filesystem readback: 11 commit markers, head `7b8f4c152124458ba73535f2e9da3e48`, index SHA-256 `94d1faf2f109fb2ee9b894d5aa1aaca96f80fae87b6d4401ee81aa6659466b7f`, 940 visible records, workspace ID unchanged. Export/parse/import returned 0 added and 940 unchanged. |
| Main workspace UI simplified | PASS | CDP DOM inspection found only Import and Export workspace actions; Create/Open/Regrant controls were absent. Fetch is in Sources and the replay block is gone from the page header. |
| Import and Export work | PASS | On the actual synthetic T10 target filesystem, JSON export produced 940 records, parsing returned 940, and same-workspace import safely preserved all 940. |
| Existing business/storage contracts | PARTIAL | Collections loaded from the configured backend adapter; v5 detail code remains in Keyword Detail. Focused storage/Collections/transfer tests passed. Full UI behavior parity and interruption/delete acceptance remain open. |
| Integrity, recovery and path isolation | PARTIAL | Backend tests exercised real temporary filesystem paths, rejection of traversal/out-of-root paths and symlink escape, plus same-root read/write. Existing T10 target reports one pre-existing uncommitted generation (`6ff947abcb944f3799a4ae4748da64ad`); it was retained. The legacy T10 atomic-delete interruption scenario has not yet been run through the new access layer. |

## Verification run

- Frontend focused suites: 44/44 passed (`workspace-storage`, `workspace-collections`, `workspace-transfer`).
- Backend focused suites: 20 tests and 46 subtests passed (`test_local_workspace_storage`, `test_workspace_security`, `test_workspace_ui`).
- JavaScript syntax checks, Python compile checks and `git diff --check` passed.
- CDP at `127.0.0.1:9223`: configured target path, opened the same workspace after app/backend reload and in a new isolated browser context, inspected the UI, and performed an export/import round trip against the actual synthetic workspace on disk.

## T10 remaining acceptance

T10 stays `MANUAL_VERIFICATION_PENDING`. Complete these two checks on the configured workspace path and retain the source as SYNTHETIC:

1. Import the same Collection again and verify idempotent readback with no duplicate memberships or lineage records.
2. Inject an atomic-delete interruption/failure, verify the last committed state remains readable and the app reports recovery truthfully, then retry and verify safe completion.

The source workspace import panel currently requires one owner-initiated source-folder selection. The ordinary active-workspace flow does not require one. No T11/T12 task was started, no Vercel deployment was made, and no workspace data or generated probe was staged.
