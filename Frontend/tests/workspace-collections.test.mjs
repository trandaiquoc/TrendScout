import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';
import { commitWorkspaceRecords, createWorkspace, queryWorkspaceRecords } from '../public/modules/workspace-storage.js';
import {
  createWorkspaceCollection,
  deleteWorkspaceCollection,
  readWorkspaceCollections,
  setWorkspaceMembership,
  updateWorkspaceCollection,
} from '../public/modules/workspace-collections.js';

class MemoryFile {
  constructor() { this.kind = 'file'; this.value = ''; }
  async getFile() { return { text: async () => this.value }; }
  async createWritable() {
    let value = '';
    return { write: async chunk => { value += chunk; }, close: async () => { this.value = value; }, abort: async () => {} };
  }
}
class MemoryDirectory {
  constructor() { this.kind = 'directory'; this.items = new Map(); }
  async getDirectoryHandle(name, { create = false } = {}) {
    let item = this.items.get(name);
    if (!item && create) { item = new MemoryDirectory(); this.items.set(name, item); }
    if (!(item instanceof MemoryDirectory)) throw Object.assign(new Error('missing directory'), { name: 'NotFoundError' });
    return item;
  }
  async getFileHandle(name, { create = false } = {}) {
    let item = this.items.get(name);
    if (!item && create) { item = new MemoryFile(); this.items.set(name, item); }
    if (!(item instanceof MemoryFile)) throw Object.assign(new Error('missing file'), { name: 'NotFoundError' });
    return item;
  }
  async *entries() { yield* this.items.entries(); }
}

test('workspace Collections create, update, link keywords, and delete without removing source keywords', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  const keyword = {
    type: 'keyword', id: 'keyword-term', keyword: 'insulated lunch bag',
    source_id: 'google_trends_youtube_search', evidence: { top: { relative_search_interest: 25 } },
  };
  await commitWorkspaceRecords(root, {
    puts: [keyword], operation_id: webcrypto.randomUUID().replaceAll('-', ''),
  });
  const created = await createWorkspaceCollection(root, { name: 'Lunch gear', description: 'Review physical product signals' });
  assert.equal(created.committed.readback_verified, true);
  const updated = await updateWorkspaceCollection(root, created.record.id, { name: 'Insulated lunch gear' });
  assert.equal(updated.record.description, 'Review physical product signals');
  await setWorkspaceMembership(root, created.record.id, keyword.id, true);
  const linked = await readWorkspaceCollections(root);
  assert.equal(linked.collections[0].name, 'Insulated lunch gear');
  assert.equal(linked.memberships[0].keyword_id, keyword.id);
  assert.deepEqual(linked.keywords[0].evidence, keyword.evidence);
  await setWorkspaceMembership(root, created.record.id, keyword.id, false);
  await setWorkspaceMembership(root, created.record.id, keyword.id, true);
  await deleteWorkspaceCollection(root, created.record.id);
  const afterDelete = await readWorkspaceCollections(root);
  assert.equal(afterDelete.collections.length, 0);
  assert.equal(afterDelete.memberships.length, 0);
  assert.deepEqual(afterDelete.keywords, [keyword]);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword' })).items, [keyword]);
});

test('workspace Collection names are unique case-insensitively', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  await createWorkspaceCollection(root, { name: 'Home & Garden' });
  await assert.rejects(createWorkspaceCollection(root, { name: 'home & garden' }),
    error => error.code === 'WORKSPACE_COLLECTION_NAME_EXISTS');
});
