import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';
import { commitWorkspaceRecords, createWorkspace, queryWorkspaceRecords } from '../public/modules/workspace-storage.js';
import {
  createWorkspaceCollection,
  acceptWorkspaceCollectionProposal,
  applyWorkspaceClassificationResult,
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

test('accepting an AI collection proposal saves the collection and pinned memberships together', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  await commitWorkspaceRecords(root, {
    puts: [
      { type: 'keyword', id: 'keyword-one', keyword: 'camping lantern' },
      { type: 'keyword', id: 'keyword-two', keyword: 'solar lantern' },
      { type: 'collection_proposal', id: 'proposal-job-one-0', status: 'PENDING_OWNER_REVIEW',
        name: 'Portable lighting', description: 'Lighting for outdoor trips',
        support_ids: ['keyword-one', 'keyword-two'] },
    ], operation_id: webcrypto.randomUUID().replaceAll('-', ''),
  });

  const result = await acceptWorkspaceCollectionProposal(root, 'proposal-job-one-0');
  const state = await readWorkspaceCollections(root);

  assert.equal(result.committed.readback_verified, true);
  assert.equal(state.collections[0].name, 'Portable lighting');
  assert.equal(state.memberships.length, 2);
  assert.ok(state.memberships.every(item => item.origin === 'USER' && item.pinned === true));
  assert.equal(state.proposals[0].status, 'ACCEPTED');
});

test('AI apply reconciles only unpinned AI memberships and saves reviewable proposals', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  const priorMembership = { type: 'collection_membership', id: 'membership-old',
    collection_id: 'collection-old', keyword_id: 'keyword-one', origin: 'LOCAL_AI', pinned: false };
  const ownerMembership = { type: 'collection_membership', id: 'membership-owner',
    collection_id: 'collection-old', keyword_id: 'keyword-two', origin: 'USER', pinned: true };
  await commitWorkspaceRecords(root, {
    puts: [
      { type: 'keyword', id: 'keyword-one', keyword: 'camping lantern' },
      { type: 'keyword', id: 'keyword-two', keyword: 'solar lantern' },
      { type: 'collection', id: 'collection-old', name: 'Old lighting' },
      { type: 'collection', id: 'collection-new', name: 'Outdoor lighting' },
      priorMembership, ownerMembership,
    ], operation_id: webcrypto.randomUUID().replaceAll('-', ''),
  });
  const job = { type: 'ai_job', id: 'job-one', status: 'COMPLETED',
    workspace_keyword_ids: ['keyword-one', 'keyword-two'] };

  await applyWorkspaceClassificationResult(root, {
    job,
    result: { mode: 'APPLIED', processed: 1,
      assigned: [{ keyword_id: 'keyword-one', collection_id: 'collection-new', score: 0.9, reason: 'related' }],
      proposal_ids: ['proposal-from-ai'],
      classification_outcomes: [
        { keyword_id: 'keyword-one', outcome: 'ASSIGNED_EXISTING_COLLECTION' },
        { keyword_id: 'keyword-two', outcome: 'USER_PROTECTED' },
      ] },
    preview: { proposals: [{ name: 'Travel lights', description: 'Portable lights',
      support_ids: ['keyword-one', 'keyword-two'], reason: 'shared context', score: 0.8 }] },
  });
  const state = await readWorkspaceCollections(root);

  assert.ok(!state.memberships.some(item => item.id === priorMembership.id));
  assert.ok(state.memberships.some(item => item.id === ownerMembership.id));
  assert.ok(state.memberships.some(item => item.collection_id === 'collection-new'
    && item.keyword_id === 'keyword-one' && item.origin === 'LOCAL_AI'));
  assert.equal(state.proposals[0].status, 'PENDING_OWNER_REVIEW');
});

test('workspace Collection names are unique case-insensitively', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  await createWorkspaceCollection(root, { name: 'Home & Garden' });
  await assert.rejects(createWorkspaceCollection(root, { name: 'home & garden' }),
    error => error.code === 'WORKSPACE_COLLECTION_NAME_EXISTS');
});
