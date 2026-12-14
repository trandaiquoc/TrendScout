# T03 — Workspace Manager Acceptance

**Status:** `PASS` — 10/10 criteria.
**Baseline:** T02 checkpoint `e0d80320cd31c09b8c484e9f7c0fa0e219d97964`, tag `roadmap-v3-t02-2026-12-14`.
**Browser:** Chrome `158.0.8127.109`, CDP Protocol-Version `1.3`, port 9223; app `http://127.0.0.1:8002/`.

## Native workspace evidence

- Owner created real workspace A in `F:\TrendScout\data\Goal01NativeWorkspace` and real workspace B in `F:\TrendScout\data\Goal01RestoreWorkspace` with the native directory picker.
- Filesystem manifests are valid `trendscout.workspace.v1` records with distinct IDs: A `d0e384985e414778908a4a1b32a59f15`; B `8aa4a5e1867e4ddbbb607683d482620b`.
- A contains one generation, one commit, one record and one index entry. The synthetic marker `t03-isolation-marker-a` is present only in A. Record SHA-256 matches its generation operation; generation-manifest and index SHA-256 values match the commit marker. B has zero records, generations and commits.
- The marker fixture was assigned to the real file input with CDP `DOM.setFileInputFiles`; the app's normal import flow committed it to A. No directory picker, filesystem or permission was mocked.
- CDP observed B active with zero generations, then A active with one generation. After reload, workspace state was empty and Import/Export/Fetch were disabled; reopening A restored the same manifest ID, marker and generation. A/B remained isolated on filesystem readback.

## Permission loss and native regrant

- The owner first reset the site's general permission setting. Chrome showed “Reload this page to apply your updated settings”; the handle's per-folder permission remained `granted`. The app and site-settings page were reloaded as Chrome required. This reset-to-Ask did not itself revoke the existing folder grant.
- The owner then used Chrome's File System Access address-bar control to remove folder access. Chrome's documentation describes that control as the place to review and revoke granted file/folder access: [File System Access API — permission persistence](https://developer.chrome.com/docs/capabilities/web-apis/file-system-access#permission_persistence).
- Readback from the actual `FileSystemDirectoryHandle.queryPermission({mode: 'readwrite'})` returned `prompt` after revocation. The app did not receive a focus event when the Chrome address-bar permission popup closed, so CDP dispatched a `focus` event to run the app's existing focus handler. No permission state was simulated or overridden. The app then showed “Quyền thư mục đã bị thu hồi. Cấp lại quyền để tiếp tục dùng workspace hoặc mở workspace khác.” Import, Export and Fetch were disabled.
- CDP clicked the app's **Cấp lại quyền thư mục** button. The owner accepted Chrome's native permission prompt. The real handle returned `granted`; the app reopened A and showed one committed generation. Filesystem readback confirmed the original A ID and marker remained unchanged. `Browser.setPermission` was not called.

## Focused verification

- Existing `Frontend/tests/workspace-manager.test.mjs` evidence: 2/2 passed. Existing `node --check` evidence for `workspace-manager.js` and its test passed. These checks were not rerun.
- Existing T02 storage evidence for refusal to modify a non-empty directory was reused; no tests were rerun.
- `git diff --check` passed for the T03 completion checkpoint. No implementation changes were necessary. Ignored workspace folders and fixture remain uncommitted; owner changes in `Documents/DEMO_ACCEPTANCE.md` remain unstaged and untouched.

## Acceptance status

| Criterion | Status | Evidence |
|---|---|---|
| A01 Create/Open Workspace | PASS | Native create/open in A and B; CDP observed both active. |
| A02 Identity, manifest and no accidental overwrite | PASS | Distinct real manifest IDs; valid schema and hashes; existing focused non-empty-folder refusal test. |
| A03 Choose/change between two real folders | PASS | Native switch B → A observed through CDP. |
| A04 Workspace isolation | PASS | Marker exists in A only; B has zero records/commits. |
| A05 Reload/reopen preserves data and identity | PASS | Reload then native reopen restored A's same ID, marker and generation. |
| A06 No workspace or lost permission locks write actions | PASS | No-workspace controls disabled; after actual handle permission changed to `prompt`, app suspended A and disabled Import/Export/Fetch. |
| A07 Permission loss is clearly reported | PASS | App displayed the explicit revoked-folder-permission status after its real permission query. |
| A08 Native permission regrant restores workspace | PASS | Owner accepted Chrome's native prompt; same A handle returned `granted`, app reopened same ID with one committed generation. |
| A09 Focused regression, syntax and diff checks | PASS | Existing focused test 2/2 and syntax evidence retained; final diff check passed. No tests repeated. |
| A10 Tracker update and safe checkpoint publication | PASS | Tracker updated; scoped documentation commit and new non-overwriting tag pushed. |

**Progress:** 10/10 criteria (100%). T03 is complete. T04 was not started.
