import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';
import { commitWorkspaceRecords, createWorkspace, queryWorkspaceRecords } from '../public/modules/workspace-storage.js';
import {
  addWorkspaceProductReference, createWorkspaceProductIdea, deleteWorkspaceProductIdea, deleteWorkspaceProductReference,
  listWorkspaceProductIdeas, saveWorkspaceProductRecommendation,
  updateWorkspaceProductIdea, updateWorkspaceProductReference,
} from '../public/modules/workspace-products.js';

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

test('workspace Product Ideas list, edit, and favorite are committed and read back', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const idea = { type: 'product_idea', id: 'a'.repeat(32), status: 'SAVED', is_favorite: false,
    recommendation: { product_name: 'Reusable produce bags', product_category: 'Kitchen', consumer_segment: 'Home cooks' },
    user_edits: {}, created_at: '2026-12-01T00:00:00Z' };
  await commitWorkspaceRecords(root, { puts: [idea], operation_id: webcrypto.randomUUID().replaceAll('-', '') });
  assert.equal((await listWorkspaceProductIdeas(root, { query: 'kitchen' })).total, 1);
  await updateWorkspaceProductIdea(root, idea.id, { product_name: 'Washable produce bags', is_favorite: true });
  const result = await listWorkspaceProductIdeas(root, { favorite: true });
  assert.equal(result.items[0].display.product_name, 'Washable produce bags');
  assert.equal(result.items[0].display.product_category, 'Kitchen');
  assert.equal(result.items[0].is_favorite, true);
});

test('workspace Product Idea creation saves an AI recommendation idempotently', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const recommendation = {
    product_name: 'Handwoven market tote', product_category: 'Textile accessories',
    consumer_segment: 'Unvalidated research hypothesis: Practical shoppers',
    why_this_product: 'A physical product hypothesis supported by a carrying concept.',
  };
  const input = { recommendation, lineage: { input_digest: 'a'.repeat(64) },
    source_job_id: 'job-recommendation-1', recommendation_index: 0 };

  const created = await saveWorkspaceProductRecommendation(root, input);
  const repeated = await saveWorkspaceProductRecommendation(root, input);
  const saved = await queryWorkspaceRecords(root, { type: 'product_idea' });

  assert.equal(created.id, repeated.id);
  assert.equal(created.recommendation.product_name, recommendation.product_name);
  assert.equal(created.lineage.input_digest, 'a'.repeat(64));
  assert.equal(saved.items.length, 1);
  assert.equal(saved.items[0].source_ref, 'job-recommendation-1:0');
});

test('concurrent saves for one recommendation produce one workspace Product Idea', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const input = { recommendation: { product_name: 'Packable tote', product_category: 'Bags' },
    lineage: { input_digest: 'b'.repeat(64) }, source_job_id: 'job-concurrent-save', recommendation_index: 0 };

  const results = await Promise.all(Array.from({ length: 4 }, () => saveWorkspaceProductRecommendation(root, input)));
  const saved = await queryWorkspaceRecords(root, { type: 'product_idea' });

  assert.equal(saved.total, 1);
  assert.equal(new Set(results.map(item => item.id)).size, 1);
});

test('workspace allows an owner-authored Product Idea without AI lineage or evidence', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const created = await createWorkspaceProductIdea(root, {
    product_name: 'Repairable travel mug', product_category: 'Drinkware',
    consumer_segment: 'Frequent travelers', why_this_product: 'Owner research note',
  });
  const saved = await queryWorkspaceRecords(root, { type: 'product_idea' });
  assert.equal(saved.total, 1);
  assert.equal(created.origin, 'USER_CREATED');
  assert.equal(created.lineage.creation_method, 'USER');
  assert.equal(created.recommendation.product_name, 'Repairable travel mug');
  assert.equal(created.recommendation.why_this_product, 'Owner research note');
  assert.equal(Object.hasOwn(created.recommendation, 'evidence'), false);
  await assert.rejects(createWorkspaceProductIdea(root, {
    product_name: ' ', product_category: 'Drinkware',
  }), error => error.code === 'WORKSPACE_PRODUCT_IDEA_INVALID');
});

test('workspace Product Idea references validate HTTPS and support edit and delete', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const idea = { type: 'product_idea', id: 'b'.repeat(32), recommendation: { product_name: 'Storage jars' }, user_edits: {} };
  await commitWorkspaceRecords(root, { puts: [idea], operation_id: webcrypto.randomUUID().replaceAll('-', '') });
  await assert.rejects(addWorkspaceProductReference(root, idea.id, {
    title: 'Jar set', retailer: 'Shop', price: 15, currency: 'USD', listing_url: 'http://shop.test/item',
    observed_at: '2026-12-01', evidence: '', competitor_notes: '',
  }), error => error.code === 'WORKSPACE_PRODUCT_REFERENCE_INVALID');
  await assert.rejects(addWorkspaceProductReference(root, idea.id, {
    title: 'Jar set', retailer: 'Shop', price: 15, currency: 'USD', listing_url: 'https://shop.test/item',
    observed_at: '2026-99-99', evidence: '', competitor_notes: '',
  }), error => error.code === 'WORKSPACE_PRODUCT_REFERENCE_INVALID');
  await addWorkspaceProductReference(root, idea.id, {
    title: 'Jar set', retailer: 'Shop', price: 15, currency: 'usd', listing_url: 'https://shop.test/item',
    observed_at: '2026-12-01', evidence: 'Observed listing', competitor_notes: '',
  });
  const saved = (await queryWorkspaceRecords(root, { type: 'product_idea' })).items[0];
  const reference = saved.user_edits.marketplace_references[0];
  await updateWorkspaceProductReference(root, idea.id, reference.id, { price: 18 });
  assert.equal((await queryWorkspaceRecords(root, { type: 'product_idea' })).items[0].user_edits.marketplace_references[0].price, 18);
  await deleteWorkspaceProductReference(root, idea.id, reference.id);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'product_idea' })).items[0].user_edits.marketplace_references, []);
});

test('workspace Product Idea delete removes only the selected idea', async () => {
  const root = new MemoryDirectory(); await createWorkspace(root);
  const ideas = ['c'.repeat(32), 'd'.repeat(32)].map(id => ({ type: 'product_idea', id, recommendation: {} }));
  await commitWorkspaceRecords(root, { puts: ideas, operation_id: webcrypto.randomUUID().replaceAll('-', '') });
  await deleteWorkspaceProductIdea(root, ideas[0].id);
  assert.deepEqual((await queryWorkspaceRecords(root, { type: 'product_idea' })).items.map(item => item.id), [ideas[1].id]);
});
