# T04 — Integrity & Recovery Acceptance

**Status:** `PASS` — 10/10 criteria.
**Baseline:** T03 commit `1c380070cefbd714ecbf276e7232d55c106930c9`, tag `roadmap-v3-t03-final-2026-12-14`.
**Scope:** existing `Frontend/public/modules/workspace-storage.js` recovery contract and its direct storage tests. No implementation changes were needed.

## Reused evidence and real-filesystem probe

- Reused T02 evidence from `Frontend/tests/workspace-storage.test.mjs`: 18/18 focused storage tests passed, including checksum/corruption fail-closed behavior, broken parent handling, missing/corrupt derived-index fallback, and interrupted commit visibility/recovery. These tests were not rerun because the implementation is unchanged. Existing Node syntax and Ruff evidence were also reused; no Frontend lint configuration is present.
- For additional disk evidence, copied the T03 test workspace A (ID `d0e384985e414778908a4a1b32a59f15`) to an independent temporary directory under `%TEMP%`. The probe imported and exercised the actual `workspace-storage.js` module against an adapter whose directory/file operations read and write real NTFS files. This is a real-filesystem adapter probe; it is not a browser-native `FileSystemDirectoryHandle` acceptance and is not an in-memory filesystem.
- Filesystem fault injection was performed only on disposable copies: invalid workspace manifest, record bytes, generation bytes, commit marker, parent pointer, and derived index. The source workspaces A and B were not modified; after the probe A retained 1 commit/record and B retained 0 commits/records.
- Process interruption was separate from the direct file corruption cases: a child Node process ran `commitWorkspaceRecords` against the disk-backed adapter and was terminated at the pre-commit-marker boundary, after record/generation/index staging. It stopped before the new commit marker was created. This is an actual process termination over a real-filesystem copy, not the MemoryDirectory test simulation and not a power-loss durability claim.

## Results

- Valid manifest and committed record opened from the copied workspace. Record query verified the record checksum. Invalid manifest was rejected as `WORKSPACE_MANIFEST_INVALID`.
- Changing generation bytes without changing its marker produced `GENERATION_CHECKSUM_MISMATCH`; reads and later commits failed closed with `WORKSPACE_RECOVERY_REQUIRED`. Corrupt marker JSON was reported as `INVALID_JSON` and also blocked reads.
- To isolate chain validation, the copy's generation parent was changed to a syntactically valid missing ID and the generation checksum in its commit marker was recomputed. Open reported `GENERATION_PARENT_MISSING`; reads and writes were blocked. Committed files remained on disk.
- Changing a record file produced `RECORD_CHECKSUM_MISMATCH` on query. The corrupt file was preserved; the error was not converted to an empty result.
- Removing `indexes/current.json` and corrupting it independently both fell back to committed history and returned the marker record. A subsequent successful commit in each copy rebuilt a valid index and returned both committed records.
- At process interruption, the new record and generation were physically staged but had no commit marker. Open reported one `uncommitted_generations` entry; query returned only the previous committed marker. The staged record stayed on disk and invisible. A later commit succeeded; query then returned the previous marker plus the later commit, never the interrupted record. The disk copy retained three generation files, two commit markers and three record files after recovery.
- Temporary probes and copies are outside the repository and were not staged. Cleanup commands for those temporary directories were blocked by the execution policy; they remain in `%TEMP%` for inspection. No workspace data is committed.

## Acceptance status

| Criterion | Status | Evidence |
|---|---|---|
| A01 Manifest and checksum validation | PASS | Valid manifest opened; invalid manifest, record, generation and marker corruption were detected with explicit errors. |
| A02 Parent-chain integrity | PASS | Validly checksummed generation with a missing parent reported `GENERATION_PARENT_MISSING`. |
| A03 Uncommitted records remain invisible | PASS | Process-interrupted record was on disk but absent from committed query results. |
| A04 Corruption is detected | PASS | Record, generation, marker and parent corruption produced explicit errors/recovery state. |
| A05 Committed data is preserved | PASS | Prior committed marker stayed readable through interruption and later recovery; source A/B remained unchanged. |
| A06 Interrupted-write recovery on a real filesystem | PASS | Child process terminated after disk staging and before commit-marker creation; recovery behavior verified on the NTFS copy. The probe is adapter-backed, not browser-native. |
| A07 Missing/corrupt index recovery | PASS | Both variants replayed committed history; later commits rebuilt valid indexes. |
| A08 Recovery status and fail-closed behavior | PASS | Uncommitted generation was reported; invalid generation/marker/chain blocked business reads and writes without deleting files. |
| A09 Focused tests, syntax/lint and diff check | PASS | T02 focused tests and syntax evidence reused; probe syntax/execution passed; no Frontend lint configuration exists; final `git diff --check` passed. No tests were rerun. |
| A10 Tracker update, commit and push | PASS | Tracker/report updated, scoped documentation commit and new tag pushed; branch not pushed. |

**Progress:** 10/10 criteria (100%). T04 is complete. T05 was not started. The adapter-backed probe does not claim T06 browser-native acceptance.
