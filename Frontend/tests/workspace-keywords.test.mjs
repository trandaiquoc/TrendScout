import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';
import { commitWorkspaceRecords, createWorkspace } from '../public/modules/workspace-storage.js';
import { queryWorkspaceKeywords } from '../public/modules/workspace-keywords.js';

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

test('workspace Keywords filter, sort, and paginate locally while preserving source evidence', async () => {
  const root = new MemoryDirectory();
  await createWorkspace(root);
  await commitWorkspaceRecords(root, {
    operation_id: webcrypto.randomUUID().replaceAll('-', ''),
    puts: [
      { type: 'keyword', id: 'yt-a', keyword: 'ceramic travel mug', source_id: 'google_trends_youtube_search',
        observation_date: '2026-12-05', evidence: { top: { relative_search_interest: 82 }, rising: { breakout: true } } },
      { type: 'keyword', id: 'wiki-a', keyword: 'camping lantern', source_id: 'wikimedia_pageviews_top_per_country',
        observation_date: '2026-12-06', classification_status: 'CLASSIFIED', evidence: { views_ceil: 32 } },
      { type: 'keyword', id: 'none-a', keyword: 'travel organizer', source_id: 'google_trends_youtube_search',
        observation_date: '2026-12-04', evidence: {} },
      { type: 'keyword', id: 'google-a', keyword: 'reusable bags', source_id: 'google_trends_bulk',
        observation_date: '2026-12-03', evidence: {} },
      { type: 'keyword', id: 'zero-a', keyword: 'zero signal', source_id: 'wikimedia_pageviews_top_per_country',
        observation_date: '2026-12-02', evidence: { metric: 'views_ceil', value: 0 } },
      { type: 'keyword', id: 'null-a', keyword: 'unavailable signal', source_id: 'wikimedia_pageviews_top_per_country',
        observation_date: '2026-12-01', evidence: { metric: 'views_ceil', value: null, quality_flags: ['VALUE_UNAVAILABLE'] } },
      { type: 'algorithm_result', id: 'v5-a', keyword: 'camping lantern',
        source_id: 'wikimedia_pageviews_top_per_country', result: { state: 'RISING' } },
      { type: 'algorithm_result', id: 'v5-google', keyword: 'reusable bags',
        source_id: 'google_trends_top_terms', data_source_id: 'google_trends_bulk', result: { state: 'RISING' } },
      { type: 'collection_membership', id: 'membership-a', collection_id: 'outdoor', keyword_id: 'wiki-a' },
    ],
  });

  const filtered = await queryWorkspaceKeywords(root, {
    query: 'travel', source: 'google_trends_youtube_search', limit: 1, offset: 0,
  });
  assert.equal(filtered.total, 2);
  assert.equal(filtered.items[0].id, 'yt-a');
  assert.equal(filtered.next_offset, 1);
  assert.equal(filtered.items[0].evidence.top.relative_search_interest, 82);
  assert.equal(filtered.items[0].evidence.rising.breakout, true);

  const byDate = await queryWorkspaceKeywords(root, { date_from: '2026-12-05', date_to: '2026-12-05' });
  assert.deepEqual(byDate.items.map(item => item.id), ['yt-a']);
  const classified = await queryWorkspaceKeywords(root, { classification: 'CLASSIFIED' });
  assert.deepEqual(classified.items.map(item => item.id), ['wiki-a']);
  const metricEvidence = await queryWorkspaceKeywords(root, { evidence: 'metric' });
  assert.deepEqual(metricEvidence.items.map(item => item.id).sort(), ['null-a', 'wiki-a', 'yt-a', 'zero-a']);
  const missingEvidence = await queryWorkspaceKeywords(root, { evidence: 'missing' });
  assert.deepEqual(missingEvidence.items.map(item => item.id), ['none-a']);
  const otherWorkspace = new MemoryDirectory();
  await createWorkspace(otherWorkspace);
  assert.equal((await queryWorkspaceKeywords(otherWorkspace)).total, 0);

  const algorithm = await queryWorkspaceKeywords(root, { evidence: 'algorithm' });
  assert.deepEqual(algorithm.items.map((item) => item.id), ['wiki-a', 'google-a']);
  const collection = await queryWorkspaceKeywords(root, { collection_ids: ['outdoor'] });
  assert.deepEqual(collection.items.map((item) => item.id), ['wiki-a']);
  const topSort = await queryWorkspaceKeywords(root, { sort: 'keyword' });
  assert.deepEqual(topSort.items.map((item) => item.keyword), [
    'camping lantern', 'ceramic travel mug', 'reusable bags', 'travel organizer',
    'unavailable signal', 'zero signal',
  ]);
});
