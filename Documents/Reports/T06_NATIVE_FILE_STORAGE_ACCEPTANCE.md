# T06 — Native File Storage Acceptance

**Status:** `PASS` — 10/10 criteria.
**Baseline:** T05 checkpoint `40719b43e388a42f88dd61c218bd4f64fb8182b0`, tag `roadmap-v3-t05-2026-12-15`.
**Browser:** Chrome `158.0.8127.109`, CDP `1.3`, isolated profile `C:\Users\tdquo\AppData\Local\TrendScout-CDP-9223`; local app `http://127.0.0.1:8002/`.
**Implementation:** One small recovery-status rendering fix passes the workspace name from the already-open manifest into the existing localized message. No storage or recovery behavior changed. T02–T05 evidence was reused where applicable.

## Native workspace and filesystem evidence

- Created a new, empty native workspace in `F:\TrendScout\data\T06-SYNTHETIC-2026-12-15\Workspace` using the Chrome directory picker. Manifest schema is `trendscout.workspace.v1`; workspace ID is `b6cc6d3bcb354ee0a5f0da7795322240`.
- Imported a `SYNTHETIC` JSON marker through the app's regular import UI using CDP `DOM.setFileInputFiles`. Native filesystem readback verified its exact record bytes, record SHA-256, generation, commit marker, and index. The manifest, generation, and index hashes agree; query/UI readback showed the marker.
- Before fault injection the native folder contained one committed generation and one record. After recovery it contains two committed generations and two committed records. Their parent chain is valid and the current index hash matches the head commit marker.
- The workspace, fixtures and probes are under ignored `data/T06-SYNTHETIC-2026-12-15/`; none are intended for commit. T03/T05 folders were not modified.

## Native interrupted-write fault injection

- Captured the active workspace's actual `FileSystemDirectoryHandle` from the app's workspace event. A one-shot CDP runtime wrapper on the native `FileSystemDirectoryHandle.prototype.getFileHandle` rejected only the next create request for `commits/<generation>.json`. The wrapper restored the original method before throwing.
- The import flow staged the second synthetic record, generation and index on the real filesystem. The injected call failed before creating its commit marker. The app reported the partial import failure. Direct `openWorkspace` on the same native handle reported the staged generation in `recovery.uncommitted_generations`; `queryWorkspaceRecords` returned only the earlier committed record.
- A subsequent `commitWorkspaceRecords` call using the actual module and same native handle succeeded with verified readback. The interrupted record remained physically present with a valid checksum but had no commit marker and never appeared in committed query results. Existing committed data was preserved; no file was automatically removed.
- This is **native filesystem API fault injection**: real `FileSystemDirectoryHandle` writes occurred except for the one deliberately rejected marker-creation call. It is not process interruption, a browser crash, power-loss testing, or an in-memory filesystem simulation. No process-crash claim is made.

## Browser restart and reused evidence

- Sent `Browser.close` over CDP to the test-only Chrome profile after verifying its `--user-data-dir` was `TrendScout-CDP-9223`, separate from the ordinary owner Chrome profile. Relaunched Chrome with the same profile and port `9223` through direct process invocation; no security flags were disabled.
- After restart the app showed “Chưa chọn thư mục” and disabled workspace write/import controls. This confirms the app does not assume the prior handle is automatically active after restart.
- The owner selected the same T06 folder again through the native picker. CDP verified real-handle permission `granted`, unchanged workspace ID `b6cc6d3bcb354ee0a5f0da7795322240`, head generation `b6b4752ce6664eab904fa59787cba12a`, two committed generations, the same two committed record IDs and the one uncommitted generation. Filesystem readback revalidated record, generation, commit and current-index checksums. The UI reported the staged generation and that no data was deleted.
- T03 evidence is reused for workspace A/B identity/isolation, reload/reopen and native permission revocation/regrant. The only Workspace Manager change in T06 supplies the already-available workspace name to the recovery status message.
- T05 evidence is reused for native ZIP restore, independent workspace data and filesystem readback; the transfer implementation is unchanged. T04 adapter-backed process-interruption/integrity evidence remains distinct from this native FSA fault injection.

## Focused verification

- `node --check Frontend/public/modules/workspace-storage.js` — passed.
- `node --check Frontend/public/modules/workspace-manager.js` — passed.
- `node --test Frontend/tests/workspace-manager.test.mjs` — **2/2 passed** after the recovery-status name fix.
- Native readback probe verified the workspace ID, two committed markers, two-generation parent chain, current index checksum and count, and the uncommitted staged record checksum with no marker.
- Existing focused storage evidence from T02/T04 (`Frontend/tests/workspace-storage.test.mjs`, 18/18) was reused without rerunning the already-passed suite. Existing T03/T05 focused test evidence was also reused; those implementations did not change.
- No full suite, PostgreSQL integration, live provider call, browser UI automation outside CDP, or deployment was run.

## Acceptance status

| Criterion | Status | Evidence |
|---|---|---|
| A01 — Native workspace creation/opening | PASS | Native picker created the T06 workspace; app opened it and read its manifest. |
| A02 — Native filesystem write/readback | PASS | App import wrote a real record; filesystem readback verified bytes and all linked hashes. |
| A03 — Workspace identity and isolation | PASS | T03 A/B and T05 source/restore native evidence reused; unique T06 workspace ID read from its manifest. |
| A04 — Reload/reopen | PASS | T03 native reload/reopen evidence reused; no Workspace Manager/storage implementation changes. |
| A05 — Native permission revoke/regrant | PASS | T03 real permission loss/regrant evidence reused; no permission override. |
| A06 — Native ZIP restore | PASS | T05 native restore evidence reused; no transfer implementation changes. |
| A07 — Native interrupted-write recovery | PASS | Real native handle fault injection at marker creation; prior commit visible, staged record invisible, recovery state reported, later commit succeeded. |
| A08 — Browser restart/reopen and persistence | PASS | Isolated Chrome restarted; owner reopened the native folder; CDP verified same ID, permission, head generation and two committed records; checksums revalidated on disk. |
| A09 — Focused regression and integrity checks | PASS | Workspace Manager test 2/2, syntax checks and native integrity probe passed; unchanged 18/18 storage suite reused. |
| A10 — Report, tracker, commit and checkpoint tag | PASS | Report and tracker updated; scoped commit and new non-overwriting checkpoint tag published; branch not pushed. |

**Progress:** 10/10 criteria PASS (100%). The native marker-write failure was fault injection, not process interruption. T07 was not started.
