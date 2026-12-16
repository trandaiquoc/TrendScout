import assert from 'node:assert/strict';
import test from 'node:test';
import { getConfiguredWorkspaceRoot } from '../public/modules/workspace-local-filesystem.js';

test('configured workspace handles send their bound root on every filesystem request', async () => {
  const priorFetch = globalThis.fetch;
  const calls = [];
  const configuredPath = 'F:\\TrendScout\\data\\test\\Workspace';
  globalThis.fetch = async (path, options) => {
    calls.push({ path, headers: options.headers });
    if (String(path).endsWith('/config')) {
      return new Response(JSON.stringify({ path: configuredPath, status: 'CONNECTED' }), { status: 200 });
    }
    if (String(path).includes('/entries?')) {
      return new Response(JSON.stringify({ entries: [{ name: 'workspace.json', kind: 'file' }] }), { status: 200 });
    }
    if (String(path).endsWith('/records/by-fetch-id')) {
      return new Response(JSON.stringify({ records: {}, fetch_index: [] }), { status: 200 });
    }
    if (String(path).endsWith('/records/source-summary')) {
      return new Response(JSON.stringify({ records: [] }), { status: 200 });
    }
    if (String(path).includes('/file?')) return new Response('{"workspace_id":"synthetic"}', { status: 200 });
    throw new Error(`Unexpected request: ${path}`);
  };
  try {
    const { root } = await getConfiguredWorkspaceRoot();
    const [name] = (await root.entries().next()).value;
    const handle = await root.getFileHandle('workspace.json');
    const file = await handle.getFile();
    assert.equal(name, 'workspace.json');
    assert.equal(await file.text(), '{"workspace_id":"synthetic"}');
    assert.equal(calls[0].headers['X-TrendScout-Workspace-Path'], undefined);
    assert.equal(calls[1].headers['X-TrendScout-Workspace-Path'], configuredPath);
    assert.equal(calls[2].headers['X-TrendScout-Workspace-Path'], configuredPath);
    await root.findRecordsByFetchId([{ path: 'records/source_observation/undated/o1.aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.json',
      record_id: 'o1', sha256: 'a'.repeat(64), byte_length: 24 }], 'fetch-1');
    assert.equal(calls[3].path, '/api/v1/local-workspace/storage/records/by-fetch-id');
    assert.equal(calls[3].headers['X-TrendScout-Workspace-Path'], configuredPath);
    await root.summarizeSourceObservations([{ path: 'records/source_observation/undated/o1.aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.json',
      record_id: 'o1', sha256: 'a'.repeat(64), byte_length: 24 }]);
    assert.equal(calls[4].path, '/api/v1/local-workspace/storage/records/source-summary');
    assert.equal(calls[4].headers['X-TrendScout-Workspace-Path'], configuredPath);
  } finally {
    globalThis.fetch = priorFetch;
  }
});
