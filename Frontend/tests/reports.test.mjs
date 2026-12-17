import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';
import { createWorkspace, commitWorkspaceRecords } from '../public/modules/workspace-storage.js';
import { classifyEvidenceDataMode, isCurrentReportRequest, listWorkspaceRecommendationJobs } from '../public/modules/reports.js';
import { mergeWorkspaceAIJobProgress } from '../public/modules/workspace-collections.js';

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

test('Reports lists recommendation jobs scoped to the active workspace in newest-first pages', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  const jobs = [
    { type: 'ai_job', id: 'job-old', task: 'recommendations', workspace_id: 'workspace-a', status: 'COMPLETED', created_at: '2026-12-01T00:00:00Z', recommendation_count: 1 },
    { type: 'ai_job', id: 'job-new', task: 'recommendations', workspace_id: 'workspace-a', status: 'COMPLETED', created_at: '2026-12-02T00:00:00Z', recommendation_count: 2 },
    { type: 'ai_job', id: 'job-other-workspace', task: 'recommendations', workspace_id: 'workspace-b', created_at: '2026-12-03T00:00:00Z' },
    { type: 'ai_job', id: 'job-classification', task: 'classification', workspace_id: 'workspace-a', created_at: '2026-12-04T00:00:00Z' },
  ];
  await commitWorkspaceRecords(root, { puts: jobs, operation_id: webcrypto.randomUUID().replaceAll('-', '') });

  const page = await listWorkspaceRecommendationJobs(root, 'workspace-a', { limit: 1 });
  assert.equal(page.total, 2);
  assert.deepEqual(page.items.map(item => item.job_id), ['job-new']);
  assert.equal(page.items[0].recommendation_count, 2);
  assert.deepEqual(page.pointers.map(item => item.id), ['job-new', 'job-old']);
});

test('Reports keep LIVE, SYNTHETIC, mixed, and unknown evidence modes distinct', () => {
  assert.equal(classifyEvidenceDataMode([{ data_mode: 'LIVE' }]), 'LIVE');
  assert.equal(classifyEvidenceDataMode([{ data_mode: 'SYNTHETIC' }]), 'SYNTHETIC');
  assert.equal(classifyEvidenceDataMode([{ data_mode: 'LIVE' }, { data_mode: 'SYNTHETIC' }]), 'MIXED');
  assert.equal(classifyEvidenceDataMode([{ data_mode: 'SYNTHETIC' }, {}]), 'UNKNOWN');
  assert.equal(classifyEvidenceDataMode([]), 'UNKNOWN');
});

test('Reports discard responses after workspace or view context changes', () => {
  assert.equal(isCurrentReportRequest(4, 4, 'workspace-a', 'workspace-a'), true);
  assert.equal(isCurrentReportRequest(4, 5, 'workspace-a', 'workspace-a'), false);
  assert.equal(isCurrentReportRequest(4, 4, 'workspace-a', 'workspace-b'), false);
});

test('Reports marks a resumed recommendation job result available from its updated workspace pointer', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  const job = { type: 'ai_job', id: 'job-resumed', task: 'recommendations', workspace_id: 'workspace-a',
    status: 'DEFERRED', created_at: '2026-12-14T00:00:00Z',
    evidence_scope: [{ keyword_id: 'kw-live', data_mode: 'LIVE', evidence_context: [
      { evidence_id: 'obs-live', source_id: 'google_trends_bulk', metric: 'relative_search_interest', unit: 'index_0_100' },
    ] }],
    validation_diagnostics: { reason_code: 'PRODUCT_NAME_NOT_RECOGNIZED', field_path: 'recommendations[0].product_name' } };
  await commitWorkspaceRecords(root, { puts: [job], operation_id: webcrypto.randomUUID().replaceAll('-', '') });
  const completed = mergeWorkspaceAIJobProgress(job, {
    status: 'COMPLETED', processed: 1, recommendations: [{ product_name: 'Travel mug' }],
    lineage: { prompt_version: 'recommend-v1' },
  });
  await commitWorkspaceRecords(root, { puts: [completed], operation_id: webcrypto.randomUUID().replaceAll('-', '') });

  const page = await listWorkspaceRecommendationJobs(root, 'workspace-a');
  assert.equal(page.items[0].result_available, true);
  assert.equal(page.items[0].recommendation_count, 1);
  assert.equal(page.items[0].lineage.prompt_version, 'recommend-v1');
  assert.equal(page.pointers[0].evidence_scope[0].data_mode, 'LIVE');
  assert.equal(page.pointers[0].validation_diagnostics.reason_code, 'PRODUCT_NAME_NOT_RECOGNIZED');
});
