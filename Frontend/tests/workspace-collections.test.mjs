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
  recommendationIdempotencyKey,
  rejectWorkspaceCollectionProposal,
  recommendationValidationMessage,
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

test('recommendation output rejection explains the validator field without exposing provider content', () => {
  const message = recommendationValidationMessage({
    reason_code: 'NONPHYSICAL_PRODUCT_CONCEPT', field_path: 'recommendations[0].product_name',
    provider_text: 'untrusted provider payload',
  });
  assert.match(message, /NONPHYSICAL_PRODUCT_CONCEPT/);
  assert.match(message, /recommendations\[0\]\.product_name/);
  assert.doesNotMatch(message, /untrusted provider payload/);
  assert.equal(recommendationValidationMessage(null), '');
});

test('structured product business contract uses a new recommendation idempotency namespace', () => {
  const workspaceId = 'w'.repeat(32);
  const fingerprint = 'f'.repeat(64);
  const oldKey = `recommend-${workspaceId}-${fingerprint}`;
  const currentKey = recommendationIdempotencyKey(workspaceId, fingerprint);
  assert.notEqual(currentKey, oldKey);
  assert.match(currentKey, /^recommend-w{32}-business-contract-v9-f{64}$/);
  assert.ok(currentKey.length <= 128);
});

test('AI context refresh includes observations and v5 results committed after the initial load', async () => {
  const root = new MemoryDirectory();
  const workspace = await createWorkspace(root);
  const selected = { type: 'keyword', id: 'keyword-garden', keyword: 'garden hose',
    source_id: 'wikimedia_pageviews_top_per_country' };
  const state = { keywords: [selected], algorithm_results: [], source_observations: [] };
  await loadWorkspaceAIContext(await openWorkspace(root), state, ['keyword-garden']);
  assert.deepEqual(state.algorithm_results, []);
  assert.deepEqual(state.source_observations, []);

  await commitWorkspaceRecords(root, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    selected,
    { type: 'algorithm_result', id: 'v5-result-latest', source_id: 'wikimedia_pageviews_top_per_country',
      keyword: 'garden hose', algorithm_version: 'v5', input_sha256: 'a'.repeat(64) },
    { type: 'source_observation', id: 'observation-latest', keyword_id: 'keyword-garden', value: 450 },
  ] });
  await loadWorkspaceAIContext(await openWorkspace(root), state, ['keyword-garden']);

  assert.deepEqual(state.algorithm_results.map(item => item.id), ['v5-result-latest']);
  assert.deepEqual(state.source_observations.map(item => item.id), ['observation-latest']);
});

test('AI context scans a large workspace but retains only recent evidence for requested keywords', async () => {
  const root = new MemoryDirectory();
  const workspace = await createWorkspace(root);
  const selected = { type: 'keyword', id: 'keyword-selected', keyword: 'bamboo lamp', source_id: 'google_trends' };
  const puts = Array.from({ length: 5001 }, (_, index) => ({
    type: 'source_observation', id: `observation-${String(index).padStart(5, '0')}`,
    keyword_id: index < 15 ? selected.id : `unrelated-${index}`,
    observation_date: new Date(Date.UTC(2026, 0, index < 15 ? index + 1 : 1)).toISOString().slice(0, 10),
  }));
  for (let offset = 0; offset < puts.length; offset += 500) {
    await commitWorkspaceRecords(root, {
      operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: puts.slice(offset, offset + 500),
    });
  }
  const state = { keywords: [selected], algorithm_results: [], source_observations: [] };
  await loadWorkspaceAIContext(workspace, state, [selected.id]);
  assert.equal(state.source_observations.length, 12);
  assert.ok(state.source_observations.every(item => item.keyword_id === selected.id));
  assert.equal(state.source_observations[0].observation_date,
    new Date(Date.UTC(2026, 0, 15)).toISOString().slice(0, 10));
});

test('workspace Collections create, update, link keywords, and delete without removing source keywords', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  const keyword = {
    type: 'keyword', id: 'keyword-term', keyword: 'insulated lunch bag',
    source_id: 'google_trends_youtube_search', evidence: { top: { relative_search_interest: 25 } },
  };
  await commitWorkspaceRecords(root, {
    puts: [keyword,
      { type: 'source_observation', id: 'obs-term', keyword_id: keyword.id, value: 25 },
      { type: 'source_snapshot', id: 'snapshot-term', data_mode: 'SYNTHETIC' },
      { type: 'fetch_run', id: 'fetch-term', status: 'COMPLETED' },
      { type: 'algorithm_result', id: 'v5-term', keyword: keyword.keyword, algorithm_version: '5' },
    ], operation_id: webcrypto.randomUUID().replaceAll('-', ''),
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
  await commitWorkspaceRecords(root, { puts: [{ type: 'collection_top_hot', id: 'top-hot-term',
    collection_id: created.record.id, result: { status: 'AVAILABLE' } }],
  operation_id: webcrypto.randomUUID().replaceAll('-', '') });
  await commitWorkspaceRecords(root, { puts: [{ type: 'collection_proposal', id: 'proposal-accepted-term',
    status: 'ACCEPTED', accepted_collection_id: created.record.id, support_ids: [keyword.id] }],
  operation_id: webcrypto.randomUUID().replaceAll('-', '') });
  const beforeDelete = (await openWorkspace(root)).generation_count;
  const deleted = await deleteWorkspaceCollection(root, created.record.id);
  assert.equal(deleted.readback_verified, true);
  assert.equal((await openWorkspace(root)).generation_count, beforeDelete + 1);
  const afterDelete = await readWorkspaceCollections(root);
  assert.equal(afterDelete.collections.length, 0);
  assert.equal(afterDelete.memberships.length, 0);
  assert.equal(afterDelete.top_hot_reports.length, 0);
  assert.equal(afterDelete.proposals.length, 0);
  assert.deepEqual(afterDelete.keywords, [keyword]);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword' })).items, [keyword]);
  assert.equal((await queryWorkspaceRecords(root, { type: 'source_observation' })).total, 1);
  assert.equal((await queryWorkspaceRecords(root, { type: 'source_snapshot' })).total, 1);
  assert.equal((await queryWorkspaceRecords(root, { type: 'fetch_run' })).total, 1);
  assert.equal((await queryWorkspaceRecords(root, { type: 'algorithm_result' })).total, 1);
});

test('Collection delete rejects an over-limit atomic batch before changing any record', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const memberships = Array.from({ length: 1000 }, (_, index) => ({ type: 'collection_membership',
    id: `membership-limit-${index}`, collection_id: 'collection-limit', keyword_id: `keyword-${index}` }));
  await commitWorkspaceRecords(root, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-limit', name: 'Limit' }, ...memberships.slice(0, 999),
  ] });
  await commitWorkspaceRecords(root, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [memberships[999]] });
  const before = (await openWorkspace(root)).generation_count;
  await assert.rejects(deleteWorkspaceCollection(root, 'collection-limit'),
    error => error.code === 'WORKSPACE_COLLECTION_DELETE_LIMIT');
  assert.equal((await openWorkspace(root)).generation_count, before);
  const state = await readWorkspaceCollections(root);
  assert.equal(state.collections.length, 1);
  assert.equal(state.memberships.length, 1000);
});

test('Collection delete keeps the committed state intact when the marker write fails, then retries atomically', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const collection = { type: 'collection', id: 'collection-interrupted', name: 'Interrupted delete' };
  const membership = { type: 'collection_membership', id: 'membership-interrupted',
    collection_id: collection.id, keyword_id: 'keyword-interrupted' };
  const keyword = { type: 'keyword', id: 'keyword-interrupted', keyword: 'synthetic term',
    source_id: 'synthetic', evidence: { observation_id: 'source-evidence-interrupted' } };
  const evidence = { type: 'source_observation', id: 'source-evidence-interrupted',
    keyword_id: keyword.id, value: 0, observed_at: '2026-12-14T00:00:00.000Z' };
  await commitWorkspaceRecords(root, { puts: [collection, membership, keyword, evidence],
    operation_id: webcrypto.randomUUID().replaceAll('-', '') });
  const before = await openWorkspace(root);
  const commits = await root.getDirectoryHandle('commits');
  const originalGetFileHandle = commits.getFileHandle.bind(commits);
  commits.getFileHandle = async (name, options) => {
    if (options?.create) throw Object.assign(new Error('injected before commit marker'), { name: 'NotAllowedError' });
    return originalGetFileHandle(name, options);
  };
  await assert.rejects(deleteWorkspaceCollection(root, collection.id), /injected before commit marker/);
  commits.getFileHandle = originalGetFileHandle;

  const afterFailure = await openWorkspace(root);
  assert.equal(afterFailure.generation_id, before.generation_id);
  assert.equal(afterFailure.recovery.uncommitted_generations.length, 1);
  assert.deepEqual((await readWorkspaceCollections(root)).collections, [collection]);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'collection_membership' })).items, [membership]);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword' })).items, [keyword]);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'source_observation' })).items, [evidence]);

  const retried = await deleteWorkspaceCollection(root, collection.id);
  assert.equal(retried.readback_verified, true);
  const afterRetry = await openWorkspace(root);
  assert.notEqual(afterRetry.generation_id, before.generation_id);
  assert.equal(afterRetry.recovery.uncommitted_generations.length, 1);
  assert.deepEqual((await readWorkspaceCollections(root)).collections, []);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'collection_membership' })).items, []);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'keyword' })).items, [keyword]);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'source_observation' })).items, [evidence]);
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
  const pinnedAiMembership = { type: 'collection_membership', id: 'membership-ai-pinned',
    collection_id: 'collection-old', keyword_id: 'keyword-three', origin: 'LOCAL_AI', pinned: true, reason: 'owner pinned' };
  const ownerUnpinnedMembership = { type: 'collection_membership', id: 'membership-owner-unpinned',
    collection_id: 'collection-old', keyword_id: 'keyword-four', origin: 'USER', pinned: false };
  await commitWorkspaceRecords(root, {
    puts: [
      { type: 'keyword', id: 'keyword-one', keyword: 'camping lantern' },
      { type: 'keyword', id: 'keyword-two', keyword: 'solar lantern' },
      { type: 'keyword', id: 'keyword-three', keyword: 'tent lantern' },
      { type: 'keyword', id: 'keyword-four', keyword: 'camp light' },
      { type: 'collection', id: 'collection-old', name: 'Old lighting' },
      { type: 'collection', id: 'collection-new', name: 'Outdoor lighting' },
      priorMembership, ownerMembership, pinnedAiMembership, ownerUnpinnedMembership,
    ], operation_id: webcrypto.randomUUID().replaceAll('-', ''),
  });
  const job = { type: 'ai_job', id: 'job-one', status: 'COMPLETED',
    workspace_keyword_ids: ['keyword-one', 'keyword-two'] };

  await applyWorkspaceClassificationResult(root, {
    job,
    result: { mode: 'APPLIED', processed: 1,
      assigned: [
        { keyword_id: 'keyword-one', collection_id: 'collection-new', score: 0.9, reason: 'related' },
        { keyword_id: 'keyword-three', collection_id: 'collection-old', score: 0.2, reason: 'replace pin' },
        { keyword_id: 'keyword-four', collection_id: 'collection-old', score: 0.3, reason: 'replace owner' },
      ],
      proposal_ids: ['proposal-from-ai'],
      classification_outcomes: [
        { keyword_id: 'keyword-one', outcome: 'ASSIGNED_EXISTING_COLLECTION' },
        { keyword_id: 'keyword-two', outcome: 'USER_PROTECTED' },
        { keyword_id: 'keyword-three', outcome: 'ASSIGNED_EXISTING_COLLECTION' },
        { keyword_id: 'keyword-four', outcome: 'ASSIGNED_EXISTING_COLLECTION' },
      ] },
    preview: { proposals: [{ name: 'Travel lights', description: 'Portable lights',
      support_ids: ['keyword-one', 'keyword-two'], reason: 'shared context', score: 0.8 }] },
  });
  const state = await readWorkspaceCollections(root);

  assert.ok(!state.memberships.some(item => item.id === priorMembership.id));
  assert.ok(state.memberships.some(item => item.id === ownerMembership.id));
  assert.deepEqual(state.memberships.find(item => item.id === pinnedAiMembership.id), pinnedAiMembership);
  assert.deepEqual(state.memberships.find(item => item.id === ownerUnpinnedMembership.id), ownerUnpinnedMembership);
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
  await createWorkspaceCollection(root, { name: 'Ｆｏｏ' });
  await assert.rejects(createWorkspaceCollection(root, { name: 'foo' }),
    error => error.code === 'WORKSPACE_COLLECTION_NAME_EXISTS');
});

test('AI reconciliation rejects duplicate semantic memberships before changing ownership', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  await commitWorkspaceRecords(root, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-duplicate', name: 'Duplicate check' },
    { type: 'keyword', id: 'keyword-duplicate', keyword: 'synthetic duplicate check' },
    { type: 'collection_membership', id: 'membership-owner-duplicate', collection_id: 'collection-duplicate',
      keyword_id: 'keyword-duplicate', origin: 'USER', pinned: true },
    { type: 'collection_membership', id: 'membership-ai-duplicate', collection_id: 'collection-duplicate',
      keyword_id: 'keyword-duplicate', origin: 'LOCAL_AI', pinned: false },
  ] });
  const before = (await openWorkspace(root)).generation_count;
  await assert.rejects(applyWorkspaceClassificationResult(root, {
    job: { id: 'job-duplicate' },
    result: { classification_outcomes: [{ keyword_id: 'keyword-duplicate', outcome: 'ASSIGNED_EXISTING_COLLECTION' }],
      assigned: [{ keyword_id: 'keyword-duplicate', collection_id: 'collection-duplicate' }] },
    preview: { proposals: [] },
  }), error => error.code === 'WORKSPACE_COLLECTION_MEMBERSHIP_CONFLICT');
  assert.equal((await openWorkspace(root)).generation_count, before);
  assert.equal((await queryWorkspaceRecords(root, { type: 'collection_membership' })).total, 2);
});

test('bulk page membership commits once and pins selected AI memberships as USER-owned', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const digest = await webcrypto.subtle.digest('SHA-256', new TextEncoder().encode('collection-a\nkeyword-a'));
  const membershipId = `membership-${[...new Uint8Array(digest)].slice(0, 24)
    .map(byte => byte.toString(16).padStart(2, '0')).join('')}`;
  const pinnedMembershipId = 'membership-ai-pinned';
  const otherCollectionMembership = { type: 'collection_membership', id: 'membership-other-collection',
    collection_id: 'collection-b', keyword_id: 'keyword-a', origin: 'USER', pinned: true };
  await commitWorkspaceRecords(root, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-a', name: 'Kitchen' },
    { type: 'collection', id: 'collection-b', name: 'Storage' },
    { type: 'keyword', id: 'keyword-a', keyword: 'Reusable bags' },
    { type: 'keyword', id: 'keyword-b', keyword: 'Produce wrap' },
    { type: 'collection_membership', id: membershipId, collection_id: 'collection-a',
      keyword_id: 'keyword-a', origin: 'LOCAL_AI', pinned: false },
    { type: 'collection_membership', id: pinnedMembershipId, collection_id: 'collection-a',
      keyword_id: 'keyword-b', origin: 'LOCAL_AI', pinned: true },
    otherCollectionMembership,
  ] });
  const before = (await openWorkspace(root)).generation_count;

  const added = await setWorkspaceMemberships(root, 'collection-a', ['keyword-a', 'keyword-b'], true);

  const after = (await openWorkspace(root)).generation_count;
  const memberships = (await readWorkspaceCollections(root)).memberships;
  assert.equal(added.readback_verified, true);
  assert.equal(after, before + 1);
  assert.equal(memberships.length, 3);
  assert.ok(memberships.filter(item => item.collection_id === 'collection-a')
    .every(item => item.origin === 'USER' && item.pinned === true));
  assert.equal(memberships.find(item => item.id === pinnedMembershipId).origin, 'USER');
  await setWorkspaceMemberships(root, 'collection-a', ['keyword-a', 'keyword-b'], true);
  assert.equal((await openWorkspace(root)).generation_count, after);
  await setWorkspaceMemberships(root, 'collection-a', ['keyword-a', 'keyword-b'], false);
  assert.deepEqual((await readWorkspaceCollections(root)).memberships, [otherCollectionMembership]);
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
  const sourcePermissionModes = [];
  source.queryPermission = async ({ mode }) => { sourcePermissionModes.push(mode); return 'granted'; };
  await commitWorkspaceRecords(source, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-source', name: 'Outdoor gear', description: 'Reviewed signals' },
    { type: 'collection', id: 'collection-unused', name: 'Not selected' },
    { type: 'collection_membership', id: 'membership-source', collection_id: 'collection-source',
      keyword_id: 'keyword-source', origin: 'USER', pinned: true },
    { type: 'keyword', id: 'keyword-source', keyword: 'camping lantern', fetch_id: 'run-source',
      source_id: 'google_trends_bulk', source_snapshot_id: 'snapshot-source', data_mode: 'SYNTHETIC',
      evidence: { relative_search_interest: 43 } },
    { type: 'keyword', id: 'keyword-cohort', keyword: 'solar lantern', fetch_id: 'run-source',
      source_id: 'google_trends_bulk', source_snapshot_id: 'snapshot-cohort', data_mode: 'SYNTHETIC' },
    { type: 'keyword', id: 'keyword-unused', keyword: 'unused keyword', source_id: 'wikimedia_pageviews_top_per_country' },
    { type: 'source_observation', id: 'observation-source', keyword_id: 'keyword-source',
      fetch_id: 'run-source', source_snapshot_id: 'snapshot-source', source_id: 'google_trends_bulk',
      metric: 'relative_search_interest', unit: 'index_0_100', observation_date: '2026-11-29', value: 43 },
    { type: 'source_observation', id: 'observation-cohort', keyword_id: 'keyword-cohort',
      fetch_id: 'run-source', source_snapshot_id: 'snapshot-cohort', source_id: 'google_trends_bulk',
      metric: 'relative_search_interest', unit: 'index_0_100', observation_date: '2026-11-29', value: 35 },
    { type: 'source_observation', id: 'observation-unused', keyword_id: 'keyword-unused', value: 99 },
    { type: 'source_snapshot', id: 'snapshot-source', fetch_id: 'run-source',
      source_id: 'google_trends_bulk', data_mode: 'SYNTHETIC' },
    { type: 'source_snapshot', id: 'snapshot-cohort', fetch_id: 'run-source',
      source_id: 'google_trends_bulk', data_mode: 'SYNTHETIC' },
    { type: 'fetch_run', id: 'run-source', fetch_id: 'run-source', status: 'COMPLETED',
      source_snapshot_ids: ['snapshot-source', 'snapshot-cohort'] },
    { type: 'algorithm_result', id: 'v5-source', algorithm_id: 'source-trend-state', algorithm_version: '5',
      source_id: 'google_trends_top_terms', data_source_id: 'google_trends_bulk', keyword: 'camping lantern',
      metric: 'relative_search_interest', unit: 'index_0_100', analysis_date: '2026-11-29', data_mode: 'SYNTHETIC',
      input_observation_ids: ['observation-source'], cohort_observation_ids: ['observation-source', 'observation-cohort'],
      input_sha256: 'a'.repeat(64), result: { status: 'COMPLETED', state: 'RISING' } },
    { type: 'collection_top_hot', id: 'top-hot-source', collection_id: 'collection-source',
      generated_at: '2026-12-14T00:00:00Z', result: { status: 'AVAILABLE' } },
    { type: 'collection_proposal', id: 'proposal-source-accepted', status: 'ACCEPTED',
      accepted_collection_id: 'collection-source', support_ids: ['keyword-source'],
      evidence_ids: ['observation-source'] },
  ] });
  sourcePermissionModes.length = 0;
  const sourceGenerationBefore = (await openWorkspace(source, { mode: 'read' })).generation_id;

  const imported = await importWorkspaceCollection(target, source, 'collection-source', {
    sourceWorkspaceId: sourceWorkspace.workspace_id, targetWorkspaceId: targetWorkspace.workspace_id,
  });
  const repeated = await importWorkspaceCollection(target, source, 'collection-source', {
    sourceWorkspaceId: sourceWorkspace.workspace_id, targetWorkspaceId: targetWorkspace.workspace_id,
  });
  const collections = await readWorkspaceCollections(target);

  assert.equal(imported.imported_count, 12);
  assert.equal(imported.readback_verified, true);
  assert.equal(repeated.imported_count, 0);
  assert.equal(repeated.unchanged_count, 12);
  assert.equal(repeated.readback_verified, true);
  assert.deepEqual(collections.collections.map(item => item.id), ['collection-source']);
  assert.deepEqual(collections.memberships.map(item => item.keyword_id), ['keyword-source']);
  assert.deepEqual(collections.keywords.map(item => item.id).sort(), ['keyword-cohort', 'keyword-source']);
  assert.deepEqual((await queryWorkspaceRecords(target, { type: 'source_observation' })).items.map(item => item.id),
    ['observation-cohort', 'observation-source']);
  assert.equal((await queryWorkspaceRecords(target, { type: 'source_snapshot' })).total, 2);
  assert.equal((await queryWorkspaceRecords(target, { type: 'fetch_run' })).total, 1);
  assert.equal((await queryWorkspaceRecords(target, { type: 'collection_top_hot' })).total, 1);
  assert.equal((await queryWorkspaceRecords(target, { type: 'collection_proposal' })).total, 1);
  const result = (await queryWorkspaceRecords(target, { type: 'algorithm_result' })).items[0];
  assert.equal(result.input_sha256, 'a'.repeat(64));
  assert.equal(result.algorithm_version, '5');
  const importedObservationIds = new Set((await queryWorkspaceRecords(target, { type: 'source_observation' })).items.map(item => item.id));
  assert.ok(result.input_observation_ids.every(id => importedObservationIds.has(id)));
  assert.ok(result.cohort_observation_ids.every(id => importedObservationIds.has(id)));
  assert.ok(sourcePermissionModes.length > 0 && sourcePermissionModes.every(mode => mode === 'read'));
  assert.equal((await openWorkspace(source, { mode: 'read' })).generation_id, sourceGenerationBefore);
  assert.equal(targetWorkspace.workspace_id, (await openWorkspace(target)).workspace_id);
});

test('Collection import resumes after an interrupted later chunk and verifies every record', async () => {
  const source = new MemoryDirectory(); const target = new MemoryDirectory();
  await createWorkspace(source); await createWorkspace(target);
  const records = [{ type: 'collection', id: 'collection-large', name: 'Large collection' }];
  for (let index = 0; index < 251; index += 1) {
    const suffix = String(index).padStart(3, '0');
    records.push({ type: 'collection_membership', id: `membership-${suffix}`,
      collection_id: 'collection-large', keyword_id: `keyword-${suffix}`, origin: 'USER', pinned: true });
    records.push({ type: 'keyword', id: `keyword-${suffix}`, keyword: `synthetic ${suffix}`,
      source_id: 'wikimedia_pageviews_top_per_country', data_mode: 'SYNTHETIC' });
  }
  const sourceBefore = (await openWorkspace(source)).generation_id;
  await commitWorkspaceRecords(source, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: records });
  const sourceAfterSeed = (await openWorkspace(source)).generation_id;
  const commits = await target.getDirectoryHandle('commits');
  const originalGetFileHandle = commits.getFileHandle.bind(commits);
  let createCount = 0;
  commits.getFileHandle = async (name, options) => {
    if (options?.create && ++createCount === 2) {
      throw Object.assign(new Error('synthetic second-chunk interruption'), { name: 'NotAllowedError' });
    }
    return originalGetFileHandle(name, options);
  };

  await assert.rejects(importWorkspaceCollection(target, source, 'collection-large'), error => {
    assert.equal(error.import_report.status, 'PARTIAL_FAILURE');
    assert.equal(error.import_report.imported_count, 500);
    return true;
  });
  assert.equal((await queryWorkspaceRecords(target, { type: 'collection_membership' })).total, 251);
  commits.getFileHandle = originalGetFileHandle;

  const retried = await importWorkspaceCollection(target, source, 'collection-large');
  assert.equal(retried.status, 'IMPORTED');
  assert.equal(retried.imported_count, 3);
  assert.equal(retried.unchanged_count, 500);
  assert.equal(retried.readback_verified, true);
  assert.equal((await queryWorkspaceRecords(target, { type: 'collection_membership' })).total, 251);
  assert.equal((await queryWorkspaceRecords(target, { type: 'keyword' })).total, 251);
  assert.equal((await openWorkspace(source)).generation_id, sourceAfterSeed);
  assert.notEqual(sourceBefore, sourceAfterSeed);
});

test('Collection import rejects the active workspace and name collisions before writing', async () => {
  const source = new MemoryDirectory(); const target = new MemoryDirectory();
  const sourceWorkspace = await createWorkspace(source); const targetWorkspace = await createWorkspace(target);
  await commitWorkspaceRecords(source, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-source', name: 'Outdoor gear' },
  ] });
  await assert.rejects(importWorkspaceCollection(source, source, 'collection-source'),
    error => error.code === 'WORKSPACE_COLLECTION_IMPORT_SAME_WORKSPACE');
  const sameWorkspaceHandle = Object.assign(Object.create(Object.getPrototypeOf(source)), { items: source.items });
  await assert.rejects(importWorkspaceCollection(source, sameWorkspaceHandle, 'collection-source'),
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

test('Collection import rejects a target identity conflict before changing its generation', async () => {
  const source = new MemoryDirectory(); const target = new MemoryDirectory();
  await createWorkspace(source); await createWorkspace(target);
  await commitWorkspaceRecords(source, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [
    { type: 'collection', id: 'collection-conflict', name: 'Conflict check' },
    { type: 'collection_membership', id: 'membership-conflict', collection_id: 'collection-conflict',
      keyword_id: 'keyword-conflict', origin: 'USER', pinned: true },
    { type: 'keyword', id: 'keyword-conflict', keyword: 'source value' },
  ] });
  const targetRecord = { type: 'keyword', id: 'keyword-conflict', keyword: 'target value' };
  await commitWorkspaceRecords(target, { operation_id: webcrypto.randomUUID().replaceAll('-', ''), puts: [targetRecord] });
  const before = (await openWorkspace(target)).generation_count;
  await assert.rejects(importWorkspaceCollection(target, source, 'collection-conflict'),
    error => error.code === 'IMPORT_IDENTITY_COLLISION');
  assert.equal((await openWorkspace(target)).generation_count, before);
  assert.deepEqual((await queryWorkspaceRecords(target, { type: 'keyword' })).items, [targetRecord]);
  assert.equal((await queryWorkspaceRecords(target, { type: 'collection' })).total, 0);
});
