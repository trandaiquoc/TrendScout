# T03 — Workspace Manager Acceptance (partial checkpoint)

**Status:** `MANUAL_VERIFICATION_PENDING`  
**Baseline:** T02 checkpoint `e0d80320cd31c09b8c484e9f7c0fa0e219d97964`, tag `roadmap-v3-t02-2026-12-14`.  
**Current browser:** Chrome DevTools CDP at port 9223; local app page `http://127.0.0.1:8002/`. No browser automation other than CDP was used.

## Verified so far

- `Frontend/tests/workspace-manager.test.mjs`: 2 passed, 0 failed, 0 skipped. This suite was run once for T03; no permission-mock test was added or repeated.
- `node --check` passed for `Frontend/public/modules/workspace-manager.js` and `Frontend/tests/workspace-manager.test.mjs`.
- CDP snapshot after a clean page reload showed “Chưa chọn thư mục dữ liệu”; Import, Export and Fetch were disabled. This verifies the no-active-workspace UI state only.
- The CDP click of “Tạo trong thư mục trống” returned the UI to “Đã hủy chọn thư mục.” CDP cannot select a native folder. No workspace was created by that attempt.
- The two existing test directories `F:\TrendScout\data\Goal01NativeWorkspace` (A) and `F:\TrendScout\data\Goal01RestoreWorkspace` (B) were confirmed empty before use. They and `data/T03-Workspace-A-Marker.json` are ignored test artifacts; no workspace files or owner data were committed.

## Owner native verification still required

The owner was asked to perform one native interaction batch in Chrome at `http://127.0.0.1:8002/`:

1. Create a workspace in folder A and accept the native permission prompt.
2. Import the synthetic marker `F:\TrendScout\data\T03-Workspace-A-Marker.json` into A as a data point for isolation checking only; this is not T05 import/export acceptance.
3. Create a separate workspace in folder B.
4. Reload and reopen A, then B, then A.
5. With A active, reset the site's file/File editing permission for `127.0.0.1:8002`; return to the app, verify the permission-loss message, select “Cấp quyền lại,” and accept the native prompt.

After the owner reports completion, verify through CDP that the active workspace name/status and permission-loss/regrant behavior are correct. Read both folders directly and record workspace IDs, manifest validity, generation/record counts, and marker presence/absence. Keep workspace data ignored and uncommitted.

## Acceptance status

| Criterion | Status | Evidence/gap |
|---|---|---|
| A01 Create/Open Workspace | MANUAL_VERIFICATION_PENDING | Native creation/open not completed. |
| A02 Workspace identity and manifest; do not overwrite populated folders | MANUAL_VERIFICATION_PENDING | Test folders are empty; no real workspace manifest exists yet. |
| A03 Choose/change between two real folders | MANUAL_VERIFICATION_PENDING | Owner native selection is pending. |
| A04 Workspace isolation | MANUAL_VERIFICATION_PENDING | Marker fixture prepared but not imported; no folder state written. |
| A05 Reload/reopen preserves data and identity | MANUAL_VERIFICATION_PENDING | Requires created native workspaces and owner selection. |
| A06 No-workspace or permission-loss write controls are locked | MANUAL_VERIFICATION_PENDING | No-workspace disabled controls verified; native permission-loss case pending. |
| A07 Permission loss is clearly reported | MANUAL_VERIFICATION_PENDING | Native revocation was not performed. |
| A08 Native permission regrant reopens the same workspace | MANUAL_VERIFICATION_PENDING | Native permission prompt was not reached. |
| A09 Focused regression, syntax and diff checks | PASS | Workspace Manager 2/2; Node syntax checks and `git diff --check` pass. |
| A10 Tracker update and safe checkpoint publication | PASS | Tracker records T03 pending; new checkpoint tag is published for this partial handoff. |

**Progress:** 2/10 criteria (20%). Native acceptance remains pending; this is not a T03 PASS. No T04 work began.
