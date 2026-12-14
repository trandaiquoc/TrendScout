import { WorkspaceError, commitWorkspaceRecords, queryWorkspaceRecords } from './workspace-storage.js';

const MAX_RECORDS = 5000;
const EDITABLE_FIELDS = new Set(['product_name', 'product_category', 'consumer_segment', 'why_this_product']);
const STATUSES = new Set(['SAVED', 'SHORTLIST', 'RESEARCHING', 'NEEDS_REVIEW', 'VALIDATED', 'ARCHIVED']);

async function allIdeas(root) {
  const items = [];
  let after_id = null;
  do {
    const page = await queryWorkspaceRecords(root, { type: 'product_idea', limit: 500, after_id });
    items.push(...page.items);
    if (items.length > MAX_RECORDS) throw new WorkspaceError('WORKSPACE_QUERY_LIMIT');
    after_id = page.next_after_id;
  } while (after_id !== null);
  return items;
}

async function commit(root, { puts = [], deletes = [] }) {
  const operation_id = globalThis.crypto?.randomUUID?.().replaceAll('-', '');
  if (!operation_id) throw new WorkspaceError('CRYPTO_UNAVAILABLE');
  const result = await commitWorkspaceRecords(root, { puts, deletes, operation_id });
  if (!result.readback_verified) throw new WorkspaceError('WORKSPACE_READBACK_FAILED');
  return result;
}

function displayIdea(idea) {
  const recommendation = idea.recommendation && typeof idea.recommendation === 'object' ? idea.recommendation : {};
  const edits = idea.user_edits && typeof idea.user_edits === 'object' ? idea.user_edits : {};
  const expiry = Date.parse(idea.lineage?.result_expires_at || '');
  return {
    ...idea,
    display: { ...recommendation, ...Object.fromEntries([...EDITABLE_FIELDS].filter(field => edits[field] !== undefined).map(field => [field, edits[field]])) },
    evidence_status: Number.isFinite(expiry) ? (expiry > Date.now() ? 'CURRENT' : 'EXPIRED') : 'UNKNOWN',
  };
}

function isIsoCalendarDate(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const year = Number(value.slice(0, 4));
  if (year < 1) return false;
  const parsed = new Date(`${value}T00:00:00.000Z`);
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

export async function listWorkspaceProductIdeas(root, { query = '', favorite = false, idea_id = '', limit = 50, offset = 0 } = {}) {
  const normalized = String(query).trim().toLocaleLowerCase();
  let rows = (await allIdeas(root)).map(displayIdea).filter(item => {
    if (idea_id && item.id !== idea_id) return false;
    if (favorite && item.is_favorite !== true) return false;
    const searchable = [item.display.product_name, item.display.product_category,
      item.display.consumer_segment, item.display.why_this_product].join(' ').toLocaleLowerCase();
    return !normalized || searchable.includes(normalized);
  });
  rows.sort((a, b) => String(b.updated_at || b.created_at || '').localeCompare(String(a.updated_at || a.created_at || ''))
    || String(a.id).localeCompare(String(b.id)));
  const total = rows.length;
  const pageLimit = Number.isInteger(limit) && limit > 0 && limit <= 100 ? limit : 50;
  const start = Number.isInteger(offset) && offset >= 0 ? Math.min(offset, total) : 0;
  rows = rows.slice(start, start + pageLimit);
  return { items: rows, total, next_offset: start + rows.length < total ? start + rows.length : null };
}

export async function saveWorkspaceProductRecommendation(root, {
  recommendation, lineage = {}, source_job_id, recommendation_index,
}) {
  if (!recommendation || typeof recommendation !== 'object'
      || typeof recommendation.product_name !== 'string' || !recommendation.product_name.trim()
      || recommendation.product_name.length > 120
      || typeof recommendation.product_category !== 'string' || !recommendation.product_category.trim()
      || recommendation.product_category.length > 120
      || typeof source_job_id !== 'string' || !source_job_id
      || source_job_id.length > 128
      || !Number.isInteger(recommendation_index) || recommendation_index < 0) {
    throw new WorkspaceError('WORKSPACE_PRODUCT_IDEA_INVALID');
  }
  const ideas = await allIdeas(root);
  const source_ref = `${source_job_id}:${recommendation_index}`;
  const existing = ideas.find(item => item.source_ref === source_ref);
  if (existing) return displayIdea(existing);
  if (ideas.length >= MAX_RECORDS) throw new WorkspaceError('WORKSPACE_QUERY_LIMIT');
  if (!globalThis.crypto?.subtle?.digest) throw new WorkspaceError('CRYPTO_UNAVAILABLE');
  const digest = await globalThis.crypto.subtle.digest('SHA-256', new TextEncoder().encode(source_ref));
  const id = `recommendation-${[...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('').slice(0, 40)}`;
  const now = new Date().toISOString();
  const record = {
    type: 'product_idea', id, source_ref,
    recommendation, lineage: lineage && typeof lineage === 'object' && !Array.isArray(lineage) ? lineage : {},
    user_edits: {}, status: 'SAVED', is_favorite: false,
    created_at: now, updated_at: now,
  };
  await commit(root, { puts: [record] });
  return displayIdea(record);
}

export async function createWorkspaceProductIdea(root, {
  product_name, product_category, consumer_segment = '', why_this_product = '',
}) {
  const fields = { product_name, product_category, consumer_segment, why_this_product };
  const limits = { product_name: 120, product_category: 120, consumer_segment: 300, why_this_product: 700 };
  for (const [field, value] of Object.entries(fields)) {
    if (typeof value !== 'string' || value.length > limits[field]
        || (!value.trim() && field !== 'consumer_segment' && field !== 'why_this_product')) {
      throw new WorkspaceError('WORKSPACE_PRODUCT_IDEA_INVALID');
    }
  }
  const ideas = await allIdeas(root);
  if (ideas.length >= MAX_RECORDS) throw new WorkspaceError('WORKSPACE_QUERY_LIMIT');
  const now = new Date().toISOString();
  const id = crypto.randomUUID().replaceAll('-', '');
  const record = {
    type: 'product_idea', id, source_ref: `user:${id}`, origin: 'USER_CREATED',
    recommendation: Object.fromEntries(Object.entries(fields).map(([key, value]) => [key, value.trim()])),
    lineage: { creation_method: 'USER' }, user_edits: {}, status: 'SAVED', is_favorite: false,
    created_at: now, updated_at: now,
  };
  await commit(root, { puts: [record] });
  return displayIdea(record);
}

async function findIdea(root, id) {
  const idea = (await allIdeas(root)).find(item => item.id === id);
  if (!idea) throw new WorkspaceError('WORKSPACE_PRODUCT_IDEA_NOT_FOUND');
  return idea;
}

export async function updateWorkspaceProductIdea(root, id, updates) {
  const current = await findIdea(root, id);
  const next = { ...current, updated_at: new Date().toISOString() };
  const edits = { ...(current.user_edits || {}) };
  for (const [field, value] of Object.entries(updates || {})) {
    if (EDITABLE_FIELDS.has(field)) {
      const max = field === 'why_this_product' ? 700 : field === 'consumer_segment' ? 300 : 120;
      if (typeof value !== 'string' || value.length > max || (!value.trim() && field !== 'consumer_segment')) {
        throw new WorkspaceError('WORKSPACE_PRODUCT_IDEA_INVALID');
      }
      edits[field] = value.trim();
    } else if (field === 'is_favorite' && typeof value === 'boolean') next.is_favorite = value;
    else if (field === 'status' && STATUSES.has(value)) next.status = value;
    else throw new WorkspaceError('WORKSPACE_PRODUCT_IDEA_INVALID');
  }
  if (!Object.keys(updates || {}).length) throw new WorkspaceError('WORKSPACE_PRODUCT_IDEA_INVALID');
  next.user_edits = edits;
  await commit(root, { puts: [next] });
  return displayIdea(next);
}

function validateReference(value, partial = false) {
  const fields = ['title', 'retailer', 'price', 'currency', 'listing_url', 'observed_at', 'evidence', 'competitor_notes'];
  const result = {};
  for (const field of fields) {
    if (value[field] === undefined && partial) continue;
    const item = value[field] ?? (field === 'price' ? null : '');
    if (field === 'title' && (typeof item !== 'string' || item.trim().length < 2 || item.length > 120)) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_INVALID');
    if (field === 'retailer' && (typeof item !== 'string' || !item.trim() || item.length > 80)) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_INVALID');
    if (field === 'price' && item !== null && (typeof item !== 'number' || !Number.isFinite(item) || item < 0 || item > 1_000_000)) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_INVALID');
    if (field === 'currency' && (typeof item !== 'string' || !/^[A-Za-z]{3}$/.test(item))) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_INVALID');
    if (field === 'listing_url') {
      let url; try { url = new URL(item); } catch { throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_INVALID'); }
      if (url.protocol !== 'https:' || url.username || url.password) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_INVALID');
      result[field] = url.href; continue;
    }
    if (field === 'observed_at' && !isIsoCalendarDate(item)) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_INVALID');
    if (['evidence', 'competitor_notes'].includes(field) && (typeof item !== 'string' || item.length > 800)) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_INVALID');
    result[field] = typeof item === 'string' ? item.trim() : item;
  }
  if (partial && !Object.keys(result).length) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_INVALID');
  if (result.currency) result.currency = result.currency.toUpperCase();
  return result;
}

export async function addWorkspaceProductReference(root, id, value) {
  const idea = await findIdea(root, id);
  const edits = { ...(idea.user_edits || {}) };
  const references = Array.isArray(edits.marketplace_references) ? [...edits.marketplace_references] : [];
  if (references.length >= 20 || (await allIdeas(root)).reduce((count, item) => count + (item.user_edits?.marketplace_references?.length || 0), 0) >= 300) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_LIMIT');
  const now = new Date().toISOString();
  references.push({ ...validateReference(value), id: crypto.randomUUID().replaceAll('-', ''), created_at: now, updated_at: now });
  edits.marketplace_references = references;
  const next = { ...idea, user_edits: edits, updated_at: now };
  await commit(root, { puts: [next] });
  return next;
}

export async function updateWorkspaceProductReference(root, id, referenceId, updates) {
  const idea = await findIdea(root, id);
  const edits = { ...(idea.user_edits || {}) };
  const references = Array.isArray(edits.marketplace_references) ? [...edits.marketplace_references] : [];
  const index = references.findIndex(item => item.id === referenceId);
  if (index < 0) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_NOT_FOUND');
  references[index] = { ...references[index], ...validateReference(updates, true), updated_at: new Date().toISOString() };
  edits.marketplace_references = references;
  const next = { ...idea, user_edits: edits, updated_at: new Date().toISOString() };
  await commit(root, { puts: [next] });
  return next;
}

export async function deleteWorkspaceProductReference(root, id, referenceId) {
  const idea = await findIdea(root, id);
  const edits = { ...(idea.user_edits || {}) };
  const references = Array.isArray(edits.marketplace_references) ? edits.marketplace_references : [];
  const kept = references.filter(item => item.id !== referenceId);
  if (kept.length === references.length) throw new WorkspaceError('WORKSPACE_PRODUCT_REFERENCE_NOT_FOUND');
  edits.marketplace_references = kept;
  const next = { ...idea, user_edits: edits, updated_at: new Date().toISOString() };
  await commit(root, { puts: [next] });
  return next;
}

export async function deleteWorkspaceProductIdea(root, id) {
  await findIdea(root, id);
  await commit(root, { deletes: [{ type: 'product_idea', id }] });
}
