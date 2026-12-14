import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';
import { commitWorkspaceRecords, createWorkspace, openWorkspace, queryWorkspaceRecords } from '../public/modules/workspace-storage.js';
import {
  createWorkspaceCollection,
  acceptWorkspaceCollectionProposal,
  applyWorkspaceClassificationResult,
  assertWorkspaceAIJobScope,
  canResumeWorkspaceAIJob,
  deleteWorkspaceCollection,
  generateWorkspaceCollectionTopHot,
  importWorkspaceCollection,
  loadWorkspaceAIContext,
  mergeWorkspaceAIJobProgress,
  rejectWorkspaceCollectionProposal,
  readWorkspaceCollections,
  setWorkspaceMembership,
  setWorkspaceMemberships,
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

test('AI job resume stays available only for resumable result states', () => {
  for (const status of ['PENDING', 'DEFERRED', 'MODEL_UNAVAILABLE', 'INVALID_OUTPUT']) {
    assert.equal(canResumeWorkspaceAIJob(status), true, status);
  }
  for (const status of ['COMPLETED', 'FAILED', 'CANCELLED', 'UNKNOWN']) {
    assert.equal(canResumeWorkspaceAIJob(status), false, status);
  }
});

test('AI job status, resume, and apply require the active workspace scope', () => {
  const job = { id: 'job-scoped', workspace_id: 'workspace-one' };
  assert.doesNotThrow(() => assertWorkspaceAIJobScope({ workspace_id: 'workspace-one' }, job));
  assert.throws(() => assertWorkspaceAIJobScope({ workspace_id: 'workspace-two' }, job),
    error => error.code === 'AI_INPUT_CHANGED');
  assert.throws(() => assertWorkspaceAIJobScope({ workspace_id: 'workspace-one' }, { id: 'legacy-job' }),
    error => error.code === 'AI_INPUT_CHANGED');
});

test('AI recommendation job progress stores the completed result summary for Reports', () => {
  const job = { type: 'ai_job', id: 'job-recommendation', task: 'recommendations',
    workspace_id: 'workspace-one', status: 'DEFERRED', processed: 0 };
  const detail = mergeWorkspaceAIJobProgress(job, {
    status: 'COMPLETED', progress: { processed: 2 }, result_expires_at: '2027-01-01T00:00:00Z',
    lineage: { model_provider: { provider_name: 'Synthetic test provider' } },
    report_result: { recommendations: [{ product_name: 'Mug' }, { product_name: 'Bottle' }] },
  });

  assert.equal(detail.status, 'COMPLETED');
  assert.equal(detail.processed, 2);
  assert.equal(detail.recommendation_count, 2);
  assert.equal(detail.lineage.model_provider.provider_name, 'Synthetic test provider');
  assert.equal(detail.result_expires_at, '2027-01-01T00:00:00Z');
  assert.equal(job.recommendation_count, undefined);
  const resumed = mergeWorkspaceAIJobProgress(job, { status: 'COMPLETED', processed: 1,
    recommendations: [{ product_name: 'Mug' }], lineage: { prompt_version: 'recommend-v1' } });
  assert.equal(resumed.recommendation_count, 1);
});

test('AI context refresh includes observations and v5 results committed after the initial load', async () => {
  const root = new MemoryDirectory();
  const workspace = await createWorkspace(root);
  const state = { algorithm_results: [], source_observations: [] };
  await loadWorkspaceAIContext(workspace, state);
  assert.deepEqual(state.algorithm_results, []);
  assert.deepEqual(state.source_observations, []);

  await commitWorkspaceRecords(root, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'algorithm_result', id: 'v5-result-latest', source_id: 'wikimedia_pageviews_top_per_country',
      keyword: 'garden hose', algorithm_version: 'v5', input_sha256: 'a'.repeat(64) },
    { type: 'source_observation', id: 'observation-latest', keyword_id: 'keyword-garden', value: 450 },
  ] });
  await loadWorkspaceAIContext(workspace, state);

  assert.deepEqual(state.algorithm_results.map(item => item.id), ['v5-result-latest']);
  assert.deepEqual(state.source_observations.map(item => item.id), ['observation-latest']);
});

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

test('rejecting a Collection proposal is saved and does not create a Collection', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  await commitWorkspaceRecords(root, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection_proposal', id: 'proposal-dismissed', status: 'PENDING_OWNER_REVIEW',
      name: 'Suggested outdoor lights', support_ids: ['keyword-one', 'keyword-two'] },
  ] });

  const result = await rejectWorkspaceCollectionProposal(root, 'proposal-dismissed');
  const state = await readWorkspaceCollections(root);

  assert.equal(result.committed.readback_verified, true);
  assert.equal(state.proposals[0].status, 'REJECTED');
  assert.equal(state.collections.length, 0);
  await assert.rejects(rejectWorkspaceCollectionProposal(root, 'proposal-dismissed'),
    error => error.code === 'COLLECTION_PROPOSAL_NOT_FOUND');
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

test('bulk page membership commits once and pins selected AI memberships as USER-owned', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const digest = await webcrypto.subtle.digest('SHA-256', new TextEncoder().encode('collection-a\nkeyword-a'));
  const membershipId = `membership-${[...new Uint8Array(digest)].slice(0, 24)
    .map(byte => byte.toString(16).padStart(2, '0')).join('')}`;
  await commitWorkspaceRecords(root, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-a', name: 'Kitchen' },
    { type: 'keyword', id: 'keyword-a', keyword: 'Reusable bags' },
    { type: 'keyword', id: 'keyword-b', keyword: 'Produce wrap' },
    { type: 'collection_membership', id: membershipId, collection_id: 'collection-a',
      keyword_id: 'keyword-a', origin: 'LOCAL_AI', pinned: false },
  ] });
  const before = (await openWorkspace(root)).generation_count;

  await setWorkspaceMemberships(root, 'collection-a', ['keyword-a', 'keyword-b'], true);

  const after = (await openWorkspace(root)).generation_count;
  const memberships = (await readWorkspaceCollections(root)).memberships;
  assert.equal(after, before + 1);
  assert.equal(memberships.length, 2);
  assert.ok(memberships.every(item => item.origin === 'USER' && item.pinned === true));
  await setWorkspaceMemberships(root, 'collection-a', ['keyword-a', 'keyword-b'], false);
  assert.equal((await readWorkspaceCollections(root)).memberships.length, 0);
});

test('workspace Top Hot reuses stateless ranking and saves its result to the selected workspace', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  await commitWorkspaceRecords(root, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-hot', name: 'Garden' },
    { type: 'keyword', id: 'keyword-hot', keyword: 'Garden hose', source_id: 'wikimedia_pageviews_top_per_country',
      data_mode: 'SYNTHETIC', source_snapshot_id: 'snapshot-hot', collected_at: '2026-12-14T00:00:00Z',
      observation_date: '2026-12-13', geography: 'US', evidence: { provider_record: {
        views_ceil: 123, project: 'en.wikipedia', country_scope: 'US_TOP_PAGES',
        secret_free_context: 'not forwarded',
      } } },
    { type: 'collection_membership', id: 'membership-hot', collection_id: 'collection-hot', keyword_id: 'keyword-hot' },
    { type: 'source_snapshot', id: 'snapshot-hot', source_id: 'wikimedia_pageviews_top_per_country',
      fetch_status: 'SUCCESS', collected_at: '2026-12-14T00:00:00Z' },
  ] });
  let request;
  const result = { schema_version: 'trendscout-collection-top-hot-v1', collection_id: 'collection-hot',
    generated_at: '2026-12-14T01:00:00Z', status: 'INSUFFICIENT_COMPARABLE_SUPPORT',
    counts: { rankable_keywords: 1 }, cohorts: [], hot_cohorts: [], trend_cohorts: [],
    storage: 'NONE' };

  const saved = await generateWorkspaceCollectionTopHot(root, 'collection-hot', async (path, input) => {
    request = { path, input };
    return result;
  });

  assert.equal(request.path, '/api/v1/stateless/collections/top-hot');
  assert.equal(request.input.body.records[0].evidence.views_ceil, 123);
  assert.equal(Object.hasOwn(request.input.body.records[0].evidence, 'provider_record'), false);
  assert.equal(saved.result.collection_id, 'collection-hot');
  const stored = await queryWorkspaceRecords(root, { type: 'collection_top_hot' });
  assert.equal(stored.total, 1);
  assert.equal(stored.items[0].result.status, 'INSUFFICIENT_COMPARABLE_SUPPORT');
});

test('Collection import copies linked business records from an independent workspace idempotently', async () => {
  const source = new MemoryDirectory(); const target = new MemoryDirectory();
  const sourceWorkspace = await createWorkspace(source); const targetWorkspace = await createWorkspace(target);
  await commitWorkspaceRecords(source, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-source', name: 'Outdoor gear', description: 'Reviewed signals' },
    { type: 'collection', id: 'collection-unused', name: 'Not selected' },
    { type: 'collection_membership', id: 'membership-source', collection_id: 'collection-source',
      keyword_id: 'keyword-source', origin: 'USER', pinned: true },
    { type: 'keyword', id: 'keyword-source', keyword: 'camping lantern', fetch_id: 'run-source',
      source_snapshot_id: 'snapshot-source', evidence: { views_ceil: 43 } },
    { type: 'keyword', id: 'keyword-unused', keyword: 'unused keyword' },
    { type: 'source_observation', id: 'observation-source', keyword_id: 'keyword-source',
      fetch_id: 'run-source', value: 43 },
    { type: 'source_observation', id: 'observation-unused', keyword_id: 'keyword-unused', value: 99 },
    { type: 'source_snapshot', id: 'snapshot-source', source_id: 'wikimedia_pageviews_top_per_country' },
    { type: 'fetch_run', id: 'run-source', fetch_id: 'run-source', status: 'COMPLETED',
      source_snapshot_ids: ['snapshot-source'] },
    { type: 'collection_top_hot', id: 'top-hot-source', collection_id: 'collection-source',
      generated_at: '2026-12-14T00:00:00Z', result: { status: 'AVAILABLE' } },
  ] });

  const imported = await importWorkspaceCollection(target, source, 'collection-source', {
    sourceWorkspaceId: sourceWorkspace.workspace_id, targetWorkspaceId: targetWorkspace.workspace_id,
  });
  const repeated = await importWorkspaceCollection(target, source, 'collection-source', {
    sourceWorkspaceId: sourceWorkspace.workspace_id, targetWorkspaceId: targetWorkspace.workspace_id,
  });
  const collections = await readWorkspaceCollections(target);

  assert.equal(imported.imported_count, 7);
  assert.equal(repeated.imported_count, 0);
  assert.equal(repeated.unchanged_count, 7);
  assert.deepEqual(collections.collections.map(item => item.id), ['collection-source']);
  assert.deepEqual(collections.memberships.map(item => item.keyword_id), ['keyword-source']);
  assert.deepEqual(collections.keywords.map(item => item.id), ['keyword-source']);
  assert.deepEqual((await queryWorkspaceRecords(target, { type: 'source_observation' })).items.map(item => item.id),
    ['observation-source']);
  assert.equal((await queryWorkspaceRecords(target, { type: 'source_snapshot' })).total, 1);
  assert.equal((await queryWorkspaceRecords(target, { type: 'fetch_run' })).total, 1);
  assert.equal((await queryWorkspaceRecords(target, { type: 'collection_top_hot' })).total, 1);
});

test('Collection import rejects the active workspace and name collisions before writing', async () => {
  const source = new MemoryDirectory(); const target = new MemoryDirectory();
  const sourceWorkspace = await createWorkspace(source); const targetWorkspace = await createWorkspace(target);
  await commitWorkspaceRecords(source, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-source', name: 'Outdoor gear' },
  ] });
  await assert.rejects(importWorkspaceCollection(source, source, 'collection-source'),
    error => error.code === 'WORKSPACE_COLLECTION_IMPORT_SAME_WORKSPACE');
  await commitWorkspaceRecords(target, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-existing', name: 'outdoor GEAR' },
  ] });

  await assert.rejects(importWorkspaceCollection(target, source, 'collection-source', {
    sourceWorkspaceId: sourceWorkspace.workspace_id, targetWorkspaceId: targetWorkspace.workspace_id,
  }), error => error.code === 'WORKSPACE_COLLECTION_NAME_EXISTS');
  assert.deepEqual((await queryWorkspaceRecords(target, { type: 'collection' })).items.map(item => item.id),
    ['collection-existing']);
});
