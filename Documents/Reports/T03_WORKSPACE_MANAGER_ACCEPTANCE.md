# T03 — Workspace Manager Acceptance (CDP/native partial checkpoint)

**Status:** `MANUAL_VERIFICATION_PENDING`
**Baseline:** T02 checkpoint `e0d80320cd31c09b8c484e9f7c0fa0e219d97964`, tag `roadmap-v3-t02-2026-12-14`.
**Browser:** Chrome DevTools CDP at port 9223, Chrome `158.0.8127.109` (Protocol-Version `1.3`), app `http://127.0.0.1:8002/`.

## Completed evidence

- The owner used the native folder picker to create a real workspace in `F:\TrendScout\data\Goal01NativeWorkspace` (A). Its on-disk `workspace.json` has schema `trendscout.workspace.v1` and workspace ID `d0e384985e414778908a4a1b32a59f15`.
- A synthetic fixture was assigned to the actual `<input type=file>` through CDP `DOM.setFileInputFiles` and the app's normal `change` handler. The UI reported one imported record. This does not mock the directory picker, File System Access API, or permission.
- Filesystem readback in A found one commit, one generation, one record and one index entry. Record SHA-256 matches the generation operation; generation and index SHA-256 values match the commit marker. The record ID is `t03-isolation-marker-a`.
- `F:\TrendScout\data\Goal01RestoreWorkspace` (B) remains empty. Both paths are test-only ignored data; no workspace data or fixture is staged.
- After a CDP reload, the page showed “Chưa chọn thư mục dữ liệu”; Import, Export and Fetch were disabled. This verifies the no-active-workspace write-control state. The workspace is not automatically restored after a reload; reopening requires choosing its directory.
- Protocol inspection of `http://127.0.0.1:9223/json/version` and `/json/protocol` established:
  - `Page.setInterceptFileChooserDialog` exists with `enabled` and optional `cancel`; it has no `mode` parameter. Sending the extra `mode: "handle"` was accepted with an empty result, but does not enable a special mode.
  - `Page.fileChooserOpened` exists for intercepted file chooser dialogs; interception was enabled and the app's `showDirectoryPicker()` action produced no such event. The picker UI returned cancellation.
  - `Page.handleFileChooser` is absent. A direct CDP call returned `-32601`, `"'Page.handleFileChooser' wasn't found"`.
  - `DOM.setFileInputFiles` exists for file input nodes and was usable for the fixture only.
  - `Browser.setPermission` exists, but was not called because it overrides permission state and cannot prove native permission loss/regrant.
- Existing T03 focused test and syntax evidence remains valid and was not rerun: `Frontend/tests/workspace-manager.test.mjs` 2/2; `node --check` for the manager module and its test. Existing storage evidence includes refusal to modify a non-empty folder (`Frontend/tests/workspace-storage.test.mjs`, previously run for T02). No mocked permission tests were rerun.

## Remaining native evidence

CDP 1.3 in this Chrome build exposes no command to choose a directory for `showDirectoryPicker()`. The unavailable `Page.handleFileChooser` is the actual protocol limitation; `DOM.setFileInputFiles` only sets an `<input type=file>`. The remaining owner actions are limited to native selection and the browser's real permission UI:

1. Create a workspace in B using `F:\TrendScout\data\Goal01RestoreWorkspace`.
2. Use Open/Change to select A, reload, then select B and A again. Codex will verify the visible identity/state and both folders after this batch.
3. With A active, revoke the site's real file access in Chrome Site settings, return to the app, then use “Cấp quyền lại” and accept Chrome's native prompt. Codex will verify the loss/regrant state and filesystem afterward.

No app security policy or browser permission override was changed. No further owner actions are needed for already completed assertions.

## Acceptance status

| Criterion | Status | Evidence/gap |
|---|---|---|
| A01 Create/Open Workspace | PASS | Owner-created native workspace A became active; app imported through its active directory handle. Native reopen after reload remains part of A05. |
| A02 Identity, manifest and no accidental overwrite | PASS | Real A manifest/schema/ID readback; generation, index and record hashes validate. Existing focused storage test verifies refusal to modify a non-empty folder. |
| A03 Choose/change between two real folders | MANUAL_VERIFICATION_PENDING | B is still empty; native selection is required to create/open B and change between A and B. |
| A04 Workspace isolation | MANUAL_VERIFICATION_PENDING | Marker exists in A; B remains empty. Need B created and switch/readback confirmation. |
| A05 Reload/reopen preserves data and identity | MANUAL_VERIFICATION_PENDING | A's real files survive reload; app correctly returns to no active workspace. Reopen and UI identity after reopen need native folder selection. |
| A06 Unselected/permission-lost write actions are locked | PASS | After reload with no selected workspace, CDP observed Import, Export and Fetch disabled. Permission-loss subcase is still covered under A07/A08's native flow. |
| A07 Permission loss is clearly reported | MANUAL_VERIFICATION_PENDING | Requires revoking real site permission. |
| A08 Native permission regrant reopens the same workspace | MANUAL_VERIFICATION_PENDING | Requires Chrome's native regrant prompt; no permission override used. |
| A09 Focused regression, syntax and diff checks | PASS | Existing focused test 2/2 and Node syntax evidence retained; no tests repeated. Diff check is run for this checkpoint. |
| A10 Tracker update and safe checkpoint publication | PASS | Tracker and this report are updated and published under a new non-overwriting T03 checkpoint tag. |

**Progress:** 5/10 criteria (50%). This is not a T03 PASS. Continue T03 only; do not start T04.
