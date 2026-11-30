import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

test('CACHE_ONLY terminal results refresh persisted Dashboard, Keywords and Collections', async () => {
  const app = await readFile(new URL('../public/app.js', import.meta.url), 'utf8');
  const terminalStart = app.indexOf('function handleFetchTerminal(');
  const terminalEnd = app.indexOf('\nconst fetchController', terminalStart);
  assert.notEqual(terminalStart, -1);
  assert.notEqual(terminalEnd, -1);

  const terminalHandler = app.slice(terminalStart, terminalEnd);
  assert.match(terminalHandler, /fetchStatus\?\.fetch_mode === 'CACHE_ONLY'/);
  assert.match(terminalHandler, /if \(cacheOnlySharedLive\) \{[\s\S]*void loadDashboardBootstrap\(\)[\s\S]*void loadCollections\(\)/);

  const recoveryStart = app.indexOf('function refreshCollectionJob(');
  const recoveryEnd = app.indexOf('\nfunction liveFetchMessage', recoveryStart);
  assert.notEqual(recoveryStart, -1);
  assert.notEqual(recoveryEnd, -1);
  const recovery = app.slice(recoveryStart, recoveryEnd);
  assert.match(recovery, /recovered === 'REUSED'[\s\S]*terminalFetch\?\.fetch_mode === 'CACHE_ONLY'[\s\S]*loadDashboardBootstrap\(\), loadCollections\(\)/);
  assert.match(recovery, /state\.activeView === 'collections' \|\| terminalFetch\?\.fetch_mode === 'CACHE_ONLY'[\s\S]*await loadCollections\(\)/);
});
