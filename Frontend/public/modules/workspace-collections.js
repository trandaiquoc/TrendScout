import {
  WorkspaceError, commitWorkspaceRecords, createWorkspaceRecordReader, openWorkspace,
  registerWorkspaceCacheInvalidator,
} from './workspace-storage.js';
import { importWorkspaceRecords } from './workspace-transfer.js';
import { requestJson } from './api.js';
import { saveWorkspaceProductRecommendation } from './workspace-products.js';
import { getLocale, t } from './i18n.js';

const PAGE_SIZE = 25;
const MAX_LOCAL_RECORDS = 5000;
const MAX_AI_OBSERVATIONS_PER_KEYWORD = 12;
const RECOMMENDATION_IDEMPOTENCY_VERSION = 'business-contract-v9';
const RESUMABLE_AI_JOB_STATUSES = new Set(['PENDING', 'DEFERRED', 'MODEL_UNAVAILABLE', 'INVALID_OUTPUT']);
let workspaceAIContextCache = new WeakMap();
let workspaceRecordReaderCache = new WeakMap();
registerWorkspaceCacheInvalidator(root => {
  if (root) {
    workspaceAIContextCache.delete(root);
    workspaceRecordReaderCache.delete(root);
  } else {
    workspaceAIContextCache = new WeakMap();
    workspaceRecordReaderCache = new WeakMap();
  }
});
const $ = (selector, root = document) => root.querySelector(selector);
const node = (tag, text = '', className = '') => {
  const item = document.createElement(tag);
  if (text !== '') item.textContent = String(text);
  if (className) item.className = className;
  return item;
};
const label = (key, fallback) => t(key) === key ? fallback : t(key);
const number = value => new Intl.NumberFormat(document.documentElement.lang || 'vi').format(Number(value) || 0);
const workspaceErrorMessage = error => label(
  `workspace.error.${error?.code || error?.body?.detail?.code || error?.body?.code || 'UNKNOWN'}`,
  error?.message || 'Could not complete the workspace operation.',
);
const collectionNameKey = value => String(value || '').normalize('NFKC').trim().toLocaleLowerCase('en-US');
const keywordKey = (sourceId, keyword) => `${sourceId || ''}\u0000${String(keyword || '').normalize('NFKC').trim().toLocaleLowerCase('en-US')}`;
function stableRecordJson(value) {
  if (Array.isArray(value)) return `[${value.map(stableRecordJson).join(',')}]`;
  if (value && typeof value === 'object') return `{${Object.keys(value).sort()
    .map(key => `${JSON.stringify(key)}:${stableRecordJson(value[key])}`).join(',')}}`;
  return JSON.stringify(value);
}

export function canResumeWorkspaceAIJob(status) {
  return RESUMABLE_AI_JOB_STATUSES.has(status);
}

export function assertWorkspaceAIJobScope(workspace, job) {
  if (!workspace?.workspace_id || workspace.workspace_id !== job?.workspace_id) {
    throw new WorkspaceError('AI_INPUT_CHANGED');
  }
}

export function mergeWorkspaceAIJobProgress(job, result) {
  const detail = result && typeof result === 'object' ? result : {};
  const report = detail.report_result && typeof detail.report_result === 'object'
    ? detail.report_result : detail;
  const recommendations = Array.isArray(report.recommendations) ? report.recommendations : null;
  const processed = Number.isInteger(detail.progress?.processed) ? detail.progress.processed
    : Number.isInteger(detail.processed) ? detail.processed : job.processed || 0;
  return {
    ...job,
    status: typeof detail.status === 'string' ? detail.status : job.status,
    processed,
    ...(job.task === 'recommendations' && recommendations
      ? { recommendation_count: recommendations.length } : {}),
    ...(detail.lineage && typeof detail.lineage === 'object' && !Array.isArray(detail.lineage)
      ? { lineage: detail.lineage } : {}),
    ...(typeof detail.result_expires_at === 'string'
      ? { result_expires_at: detail.result_expires_at } : {}),
  };
}

async function allRecords(root, type) {
  let reader = workspaceRecordReaderCache.get(root);
  if (!reader) {
    reader = await createWorkspaceRecordReader(root);
    workspaceRecordReaderCache.set(root, reader);
  }
  const items = [];
  for await (const page of reader.iterate(type, { page_size: 500 })) {
    items.push(...page.items);
    if (items.length > MAX_LOCAL_RECORDS) throw new WorkspaceError('WORKSPACE_QUERY_LIMIT');
  }
  return items;
}

async function workspaceAIContextSnapshot(workspace, keywordIds) {
  const root = workspace.root;
  let generations = workspaceAIContextCache.get(root);
  if (!generations) { generations = new Map(); workspaceAIContextCache.set(root, generations); }
  const expectedGeneration = workspace.generation_id || '';
  if (expectedGeneration && generations.has(expectedGeneration)) return generations.get(expectedGeneration);
  let reader = workspaceRecordReaderCache.get(root);
  if (!reader) {
    reader = await createWorkspaceRecordReader(root);
    workspaceRecordReaderCache.set(root, reader);
  }
  const generationId = reader.generation_id || 'unversioned';
  if (expectedGeneration && generationId !== expectedGeneration) {
    throw new WorkspaceError('AI_INPUT_CHANGED');
  }
  if (generations.has(generationId)) return generations.get(generationId);
  if (generations.has(generationId)) return generations.get(generationId);
  const pending = (async () => {
    const [algorithmResults] = await Promise.all([
      (async () => {
        const records = [];
        for await (const page of reader.iterate('algorithm_result', { page_size: 500 })) {
          records.push(...page.items);
          if (records.length > MAX_LOCAL_RECORDS) throw new WorkspaceError('WORKSPACE_QUERY_LIMIT');
        }
        return records;
      })(),
    ]);
    return { generationId, algorithmResults, byKeyword: new Map(), reader };
  })();
  generations.set(generationId, pending);
  try {
    const snapshot = await pending;
    generations.set(generationId, snapshot);
    while (generations.size > 2) generations.delete(generations.keys().next().value);
    return snapshot;
  } catch (error) {
    generations.delete(generationId);
    throw error;
  }
}

function latestObservationsForKeywords(keywordIds, snapshot) {
  return keywordIds.flatMap(id => snapshot.byKeyword.get(id) || []);
}

function observationTimestamp(item) {
  return String(item.observed_at || item.observation_date || item.week || item.date || item.updated_at || '');
}

function recommendationAbstentionMessage(assessments = []) {
  const eligible = assessments.find(item => item.product_analysis_eligible);
  if (eligible?.recommendation_reason === 'AI_ABSTAINED_NO_SUPPORTED_PRODUCT_HYPOTHESIS') {
    return label('workspace.collections.ai-products-abstained',
      'AI found no sufficiently grounded product hypothesis for this keyword. This does not measure product demand.');
  }
  const reason = assessments.find(item => item.recommendation_reason || item.analysis_reason_code
    || item.reason_code)?.recommendation_reason
    || assessments.find(item => item.analysis_reason_code || item.reason_code)?.analysis_reason_code
    || assessments.find(item => item.reason_code)?.reason_code;
  return reason ? `${label('workspace.collections.ai-products-no-candidate',
    'No product candidate was sent to AI; eligibility reason')}: ${reason}` : '';
}

export function recommendationValidationMessage(diagnostics) {
  if (!diagnostics || typeof diagnostics !== 'object' || Array.isArray(diagnostics)) return '';
  const reason = typeof diagnostics.reason_code === 'string' ? diagnostics.reason_code : 'INVALID_OUTPUT';
  const field = typeof diagnostics.field_path === 'string' ? diagnostics.field_path : '';
  if (!field) return `AI output rejected: ${reason}. No Product Idea was saved.`;
  const key = 'workspace.collections.ai-output-rejected';
  const message = t(key, { reason, field });
  return message === key
    ? `AI output rejected: ${reason} at ${field}. No Product Idea was saved.`
    : message;
}

export function recommendationIdempotencyKey(workspaceId, fingerprint) {
  return `recommend-${workspaceId}-${RECOMMENDATION_IDEMPOTENCY_VERSION}-${fingerprint}`;
}

async function write(root, { puts = [], deletes = [] }) {
  const operation_id = globalThis.crypto?.randomUUID?.().replaceAll('-', '');
  if (!operation_id) throw new WorkspaceError('CRYPTO_UNAVAILABLE');
  const result = await commitWorkspaceRecords(root, { puts, deletes, operation_id });
  if (!result.readback_verified) throw new WorkspaceError('WORKSPACE_READBACK_FAILED');
  return result;
}

function aiKeywordContext(keyword, memberships) {
  const current_memberships = memberships.filter(item => item.keyword_id === keyword.id)
    .map(item => ({ collection_id: item.collection_id,
      origin: item.origin === 'LOCAL_AI' ? 'LOCAL_AI' : 'USER',
      pinned: item.pinned === true || item.origin !== 'LOCAL_AI' }));
  return { ...keyword, current_memberships,
    user_assigned: current_memberships.some(item => item.origin === 'USER'),
    user_pinned: current_memberships.some(item => item.pinned) };
}

export function workspaceClassificationBody(workspace, keywordIds, state) {
  const keywords = keywordIds.map(id => state.keywords.find(item => item.id === id)).filter(Boolean);
  if (keywords.length !== keywordIds.length) throw new WorkspaceError('WORKSPACE_KEYWORD_NOT_FOUND');
  const normalize = value => String(value || '').normalize('NFKC').trim().toLocaleLowerCase('en-US');
  return {
    workspace_id: workspace.workspace_id, keyword_ids: keywordIds,
    keywords: keywords.map(item => ({
      ...aiKeywordContext(item, state.memberships),
      source_observations: state.source_observations.filter(observation => observation.keyword_id === item.id),
      algorithm_results: state.algorithm_results.filter(result => result.source_id === item.source_id
        || result.data_source_id === item.source_id)
        .filter(result => normalize(result.keyword) === normalize(item.keyword)).map(result => ({
        algorithm_id: result.algorithm_id, version: result.algorithm_version,
        status: result.result?.status || 'COMPLETED', reason_code: result.result?.reason_code || '',
        metric: result.metric, unit: result.unit,
        value: result.result?.score ?? result.result?.value ?? null,
        input_digest: result.input_sha256, updated_at: result.completed_at,
        result_json: result.result,
      })),
    })),
    collections: state.collections.map(({ id, name, description, version, auto_match }) => ({
      id, name, description, version: Number.isInteger(version) ? version : 1,
      auto_match: auto_match === true,
    })),
    preview: true,
  };
}

export function workspaceRecommendationBody(workspace, keywordIds, state) {
  const keywords = keywordIds.map(id => state.keywords.find(item => item.id === id)).filter(Boolean);
  if (keywords.length !== keywordIds.length) throw new WorkspaceError('WORKSPACE_KEYWORD_NOT_FOUND');
  const normalize = value => String(value || '').normalize('NFKC').trim().toLocaleLowerCase('en-US');
  const providerFields = ['fetched_at', 'observation_date', 'observation_week', 'provider_data_at',
    'project', 'country_scope', 'access', 'data_source', 'source_id', 'provider_id', 'data_mode'];
  const observationFields = ['id', 'keyword_id', 'source_id', 'provider_id', 'provider_metric_source',
    'data_mode', 'collected_at', 'observation_date', 'geography', 'metric', 'unit'];
  return {
    workspace_id: workspace.workspace_id, keyword_ids: keywordIds,
    keywords: keywords.map(item => {
      const context = aiKeywordContext(item, state.memberships);
      const evidence = item.evidence && typeof item.evidence === 'object' ? item.evidence : {};
      const sourceRecord = evidence.provider_record && typeof evidence.provider_record === 'object'
        ? evidence.provider_record : {};
      const provider_record = Object.fromEntries(providerFields
        .filter(key => sourceRecord[key] !== undefined && sourceRecord[key] !== null)
        .map(key => [key, sourceRecord[key]]));
      return {
        id: item.id, keyword: item.keyword, normalized: item.normalized || item.keyword,
        source: item.source || item.source_id, source_id: item.source_id,
        project: item.project || '', observed_at: item.observed_at || item.observation_date,
        observation_date: item.observation_date, collected_at: item.collected_at,
        data_mode: item.data_mode, geography: item.geography,
        source_snapshot_id: item.source_snapshot_id, fetch_id: item.fetch_id,
        eligible: item.eligible !== false && item.eligible !== 0,
        decision: item.decision || 'INCLUDED',
        classification_status: item.classification_status || 'UNKNOWN',
        entity_id: item.entity_id || '', categories: Array.isArray(item.categories) ? item.categories : [],
        user_assigned: context.user_assigned, user_pinned: context.user_pinned,
        current_memberships: context.current_memberships,
        removed_collection_ids: Array.isArray(item.removed_collection_ids) ? item.removed_collection_ids : [],
        override_updated_at: item.override_updated_at || '',
        evidence: { provider_record },
        source_observations: state.source_observations
          .filter(observation => observation.keyword_id === item.id)
          .map(observation => Object.fromEntries(observationFields
            .filter(key => observation[key] !== undefined && observation[key] !== null)
            .map(key => [key, observation[key]]))),
        algorithm_results: state.algorithm_results
          .filter(result => (result.source_id === item.source_id || result.data_source_id === item.source_id)
            && normalize(result.keyword) === normalize(item.keyword))
          .map(result => ({ algorithm_id: result.algorithm_id, version: result.algorithm_version,
            status: result.result?.status || 'COMPLETED', reason_code: result.result?.reason_code || '',
            metric: result.metric, unit: result.unit,
            value: result.result?.score ?? result.result?.value ?? null,
            input_digest: result.input_sha256, updated_at: result.completed_at,
            result_json: result.result })),
      };
    }),
    collections: state.collections.map(({ id, name, description, version, auto_match }) => ({
      id, name, description, version: Number.isInteger(version) ? version : 1,
      auto_match: auto_match === true,
    })),
    preview: true,
  };
}

export async function classificationFingerprint(body) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(body)));
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}

export async function loadWorkspaceAIContext(workspace, state, keywordIds = []) {
  if (!Array.isArray(keywordIds) || keywordIds.length > 10
      || keywordIds.some(id => typeof id !== 'string' || !id)) {
    throw new WorkspaceError('AI_INPUT_INVALID');
  }
  if (!keywordIds.length) {
    state.algorithm_results = [];
    state.source_observations = [];
    return;
  }
  // Snapshot once per committed generation. This avoids rescanning a 50k
  // observation corpus for each selected keyword while still refreshing after
  // a new generation is committed.
  const snapshot = await workspaceAIContextSnapshot(workspace, keywordIds);
  for (const keywordId of keywordIds) {
    if (snapshot.byKeyword.has(keywordId)) continue;
    const rows = await snapshot.reader.findSourceObservationsByKeyword(keywordId, { page_size: 1000 });
    rows.sort((a, b) => observationTimestamp(b).localeCompare(observationTimestamp(a))
      || String(a.id).localeCompare(String(b.id)));
    if (rows.length > MAX_AI_OBSERVATIONS_PER_KEYWORD) rows.length = MAX_AI_OBSERVATIONS_PER_KEYWORD;
    snapshot.byKeyword.set(keywordId, rows);
  }
  const algorithmResults = snapshot.algorithmResults;
  const sourceObservations = latestObservationsForKeywords(keywordIds, snapshot);
  const keywordsById = new Map((state.keywords || []).map(item => [item.id, item]));
  const requested = new Set(keywordIds);
  const selectedKeywords = keywordIds.map(id => keywordsById.get(id)).filter(Boolean);
  state.algorithm_results = algorithmResults.filter(result => {
    if (!requested.size) return true;
    if (requested.has(result.keyword_id)) return true;
    return selectedKeywords.some(key =>
      (result.source_id === key.source_id || result.data_source_id === key.source_id)
      && String(result.keyword || '').normalize('NFKC').trim().toLocaleLowerCase('en-US')
        === String(key.keyword || '').normalize('NFKC').trim().toLocaleLowerCase('en-US'));
  });
  state.source_observations = sourceObservations;
}

export async function readWorkspaceCollections(root) {
  const [collections, memberships, keywords, ai_jobs, proposals, top_hot_reports] = await Promise.all([
    allRecords(root, 'collection'),
    allRecords(root, 'collection_membership'),
    allRecords(root, 'keyword'),
    allRecords(root, 'ai_job'),
    allRecords(root, 'collection_proposal'),
    allRecords(root, 'collection_top_hot'),
  ]);
  return { collections, memberships, keywords, ai_jobs, proposals, top_hot_reports };
}

export async function importWorkspaceCollection(targetRoot, sourceRoot, collectionId, {
  sourceWorkspaceId = null, targetWorkspaceId = null,
} = {}) {
  if (targetRoot === sourceRoot) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SAME_WORKSPACE');
  }
  const [sourceWorkspace, targetWorkspace] = await Promise.all([
    openWorkspace(sourceRoot, { mode: 'read' }), openWorkspace(targetRoot),
  ]);
  if (sourceWorkspace.workspace_id === targetWorkspace.workspace_id
      || sourceWorkspaceId && sourceWorkspaceId !== sourceWorkspace.workspace_id
      || targetWorkspaceId && targetWorkspaceId !== targetWorkspace.workspace_id) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SAME_WORKSPACE');
  }
  const sourceCollections = await allRecords(sourceRoot, 'collection');
  const collection = sourceCollections.find(item => item.id === collectionId);
  if (!collection) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  if (collection.type !== 'collection' || typeof collection.name !== 'string'
      || !collection.name.trim() || collection.name.trim().length > 120) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INVALID');
  }
  const [sourceMemberships, sourceKeywords, targetCollections] = await Promise.all([
    allRecords(sourceRoot, 'collection_membership'), allRecords(sourceRoot, 'keyword'),
    allRecords(targetRoot, 'collection'),
  ]);
  const memberships = sourceMemberships.filter(item => item.collection_id === collectionId);
  const keywordIds = new Set(memberships.map(item => item.keyword_id));
  const keywords = sourceKeywords.filter(item => keywordIds.has(item.id));
  if (keywords.length !== keywordIds.size || memberships.some(item => item.type !== 'collection_membership'
      || !item.id || !item.keyword_id || !item.collection_id)
      || new Set(memberships.map(item => item.keyword_id)).size !== memberships.length) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
  }
  const duplicateName = targetCollections.find(item => typeof item.name === 'string'
    && collectionNameKey(item.name) === collectionNameKey(collection.name));
  if (duplicateName && duplicateName.id !== collection.id) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_NAME_EXISTS');
  }

  const [sourceObservations, savedObservations, youtubeQueries, algorithmResults,
    sourceSnapshots, sourceFetchRuns, sourceTopHotReports, sourceProposals] = await Promise.all([
    allRecords(sourceRoot, 'source_observation'), allRecords(sourceRoot, 'observation'),
    allRecords(sourceRoot, 'youtube_query'), allRecords(sourceRoot, 'algorithm_result'),
    allRecords(sourceRoot, 'source_snapshot'), allRecords(sourceRoot, 'fetch_run'),
    allRecords(sourceRoot, 'collection_top_hot'), allRecords(sourceRoot, 'collection_proposal'),
  ]);
  const importedKeywordIds = new Set(keywords.map(item => item.id));
  const relatedProposals = sourceProposals.filter(item => item.accepted_collection_id === collectionId);
  const additionalKeywordIds = new Set();
  const additionalObservationIds = new Set();
  for (const proposal of relatedProposals) {
    if (proposal.status !== 'ACCEPTED' || !Array.isArray(proposal.support_ids)) {
      throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
    }
    for (const id of proposal.support_ids) additionalKeywordIds.add(id);
  }
  const directlyRelatedKeywordIds = new Set([...importedKeywordIds, ...additionalKeywordIds]);
  const memberIdentity = new Set(sourceKeywords.filter(item => directlyRelatedKeywordIds.has(item.id))
    .map(item => keywordKey(item.source_id, item.keyword)));
  const relatedResults = algorithmResults.filter(item => memberIdentity.has(
    keywordKey(item.data_source_id || item.source_id, item.keyword)));
  const observationRecords = [...sourceObservations, ...savedObservations, ...youtubeQueries];
  const observationById = new Map();
  for (const record of observationRecords) {
    if (observationById.has(record.id)) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
    observationById.set(record.id, record);
  }
  for (const result of relatedResults) {
    if (!Array.isArray(result.input_observation_ids) || !result.input_observation_ids.length
        || !Array.isArray(result.cohort_observation_ids)) {
      throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
    }
    for (const id of [...result.input_observation_ids, ...result.cohort_observation_ids]) {
      const observation = observationById.get(id);
      if (!observation) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
      additionalObservationIds.add(id);
      if (observation.type === 'source_observation') {
        if (!observation.keyword_id) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
        additionalKeywordIds.add(observation.keyword_id);
      } else if (typeof observation.keyword === 'string') {
        const relatedKeyword = sourceKeywords.find(item => keywordKey(item.source_id, item.keyword)
          === keywordKey(observation.data_source_id || observation.source_id, observation.keyword));
        if (relatedKeyword) additionalKeywordIds.add(relatedKeyword.id);
      }
    }
  }
  for (const proposal of relatedProposals) {
    for (const id of Array.isArray(proposal.evidence_ids) ? proposal.evidence_ids : []) {
      const observation = observationById.get(id);
      if (!observation) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
      additionalObservationIds.add(id);
      if (observation.type === 'source_observation') {
        if (!observation.keyword_id) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
        additionalKeywordIds.add(observation.keyword_id);
      } else if (typeof observation.keyword === 'string') {
        const relatedKeyword = sourceKeywords.find(item => keywordKey(item.source_id, item.keyword)
          === keywordKey(observation.data_source_id || observation.source_id, observation.keyword));
        if (!relatedKeyword) throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
        additionalKeywordIds.add(relatedKeyword.id);
      }
    }
  }
  for (const id of additionalKeywordIds) {
    if (!sourceKeywords.some(item => item.id === id)) {
      throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
    }
  }
  const allImportedKeywordIds = new Set([...importedKeywordIds, ...additionalKeywordIds]);
  const observations = sourceObservations.filter(item => allImportedKeywordIds.has(item.keyword_id)
    || additionalObservationIds.has(item.id));
  const observationsById = new Map(observations.map(item => [item.id, item]));
  for (const id of additionalObservationIds) {
    const record = observationById.get(id);
    if (record && record.type !== 'source_observation') observationsById.set(id, record);
  }
  const observationClosure = [...observationsById.values()];
  const closureKeywords = sourceKeywords.filter(item => allImportedKeywordIds.has(item.id));
  if (closureKeywords.length !== allImportedKeywordIds.size) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
  }
  const fetchIds = new Set([...closureKeywords, ...observationClosure]
    .map(item => item.fetch_id).filter(Boolean));
  const fetchRuns = sourceFetchRuns.filter(item => fetchIds.has(item.fetch_id || item.id));
  const foundFetchIds = new Set(fetchRuns.flatMap(item => [item.fetch_id, item.id]).filter(Boolean));
  if ([...fetchIds].some(id => !foundFetchIds.has(id))) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
  }
  const snapshotIds = new Set([
    ...closureKeywords.map(item => item.source_snapshot_id).filter(Boolean),
    ...observationClosure.map(item => item.source_snapshot_id).filter(Boolean),
    ...fetchRuns.flatMap(item => Array.isArray(item.source_snapshot_ids) ? item.source_snapshot_ids : []),
  ]);
  for (const observation of observationClosure) {
    if (observation.type === 'source_observation' && observation.source_snapshot_id) {
      snapshotIds.add(observation.source_snapshot_id);
    }
  }
  const relatedSnapshots = sourceSnapshots.filter(item => snapshotIds.has(item.id)
    || fetchIds.has(item.fetch_id));
  const foundSnapshotIds = new Set(relatedSnapshots.map(item => item.id));
  if ([...snapshotIds].some(id => !foundSnapshotIds.has(id))) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
  }
  const topHotReports = sourceTopHotReports
    .filter(item => item.collection_id === collectionId);
  const recordsByIdentity = new Map();
  for (const record of [collection, ...memberships, ...closureKeywords, ...observationClosure,
    ...relatedResults, ...relatedSnapshots, ...fetchRuns, ...topHotReports, ...relatedProposals]) {
    const key = `${record.type}\u0000${record.id}`;
    const previous = recordsByIdentity.get(key);
    if (previous && stableRecordJson(previous) !== stableRecordJson(record)) {
      throw new WorkspaceError('WORKSPACE_COLLECTION_IMPORT_SOURCE_INCOMPLETE');
    }
    recordsByIdentity.set(key, record);
  }
  const records = [...recordsByIdentity.values()];
  if (records.length > MAX_LOCAL_RECORDS) throw new WorkspaceError('WORKSPACE_QUERY_LIMIT');
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(records)));
  const file_sha256 = [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
  const imported = await importWorkspaceRecords(targetRoot,
    { records, file_sha256, duplicate_count: 0, format: 'COLLECTION' });
  const targetRecords = new Map();
  for (const type of new Set(records.map(record => record.type))) {
    for (const record of await allRecords(targetRoot, type)) targetRecords.set(`${type}\u0000${record.id}`, record);
  }
  if (records.some(record => stableRecordJson(targetRecords.get(`${record.type}\u0000${record.id}`))
      !== stableRecordJson(record))) throw new WorkspaceError('WORKSPACE_READBACK_FAILED');
  return { ...imported, readback_verified: true };
}

export async function generateWorkspaceCollectionTopHot(root, collectionId, request = requestJson) {
  const [collections, memberships, keywords, snapshots, algorithmResults] = await Promise.all([
    allRecords(root, 'collection'), allRecords(root, 'collection_membership'),
    allRecords(root, 'keyword'), allRecords(root, 'source_snapshot'),
    allRecords(root, 'algorithm_result'),
  ]);
  const collection = collections.find(item => item.id === collectionId);
  if (!collection) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  const linkedIds = new Set(memberships.filter(item => item.collection_id === collectionId).map(item => item.keyword_id));
  const linkedKeywords = keywords.filter(item => linkedIds.has(item.id));
  if (linkedKeywords.length > 1000) throw new WorkspaceError('WORKSPACE_TOP_HOT_INPUT_LIMIT');
  const snapshotById = new Map(snapshots.map(item => [item.id, item]));
  const normalize = value => String(value || '').normalize('NFKC').trim().toLocaleLowerCase('en-US');
  const records = linkedKeywords.map(keyword => {
    const evidence = keyword.evidence && typeof keyword.evidence === 'object' ? keyword.evidence : {};
    const providerRecord = evidence.provider_record && typeof evidence.provider_record === 'object'
      ? evidence.provider_record : {};
    const snapshot = snapshotById.get(keyword.source_snapshot_id);
    const analyses = algorithmResults.filter(result => (result.data_source_id || result.source_id) === keyword.source_id
      && normalize(result.keyword) === normalize(keyword.keyword)).map(result => {
      const output = result.result && typeof result.result === 'object' ? result.result : {};
      return {
        source_id: result.source_id, metric: result.metric, unit: result.unit,
        algorithm_id: result.algorithm_id, algorithm_version: result.algorithm_version,
        status: output.status || 'COMPLETED', state: output.state,
        reason_code: output.reason_code, trend_score: output.trend_score,
        computed_hot_score: output.computed_hot_score, hot_status: output.hot_status,
        current_value: output.current_value, popularity_percentile: output.popularity_percentile,
        explanation: output.explanation, quality_flags: output.quality_flags || [],
      };
    });
    return {
      id: keyword.id, keyword: keyword.keyword, source: keyword.source_id,
      data_mode: keyword.data_mode, eligible: keyword.eligible !== false && keyword.eligible !== 0,
      observed_at: keyword.observation_date || keyword.observed_at,
      top_hot_evidence_id: keyword.source_snapshot_id || keyword.id,
      evidence: {
        views_ceil: evidence.views_ceil ?? providerRecord.views_ceil,
        fetched_at: keyword.collected_at || snapshot?.collected_at,
        observation_date: keyword.observation_date || providerRecord.observation_date,
        snapshot_status: snapshot?.fetch_status || 'UNKNOWN',
        project: providerRecord.project || evidence.project,
        country_scope: providerRecord.country_scope || evidence.country_scope || keyword.geography,
        access: providerRecord.access || evidence.access,
        observation_week: keyword.observation_date || keyword.observed_at,
        trend_analyses: analyses,
      },
    };
  });
  const result = await request('/api/v1/stateless/collections/top-hot', {
    method: 'POST', body: { collection_id: collection.id, collection_name: collection.name, records },
    locale: getLocale(),
  });
  if (result?.schema_version !== 'trendscout-collection-top-hot-v1'
      || result.collection_id !== collection.id || result.storage !== 'NONE') {
    throw new WorkspaceError('WORKSPACE_TOP_HOT_OUTPUT_INVALID');
  }
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(collection.id));
  const id = `top-hot-${[...new Uint8Array(digest)].slice(0, 24)
    .map(byte => byte.toString(16).padStart(2, '0')).join('')}`;
  const record = { type: 'collection_top_hot', id, collection_id: collection.id,
    generated_at: result.generated_at, result };
  await write(root, { puts: [record] });
  return record;
}

export async function createWorkspaceCollection(root, { name, description = '' }) {
  const normalizedName = String(name || '').trim();
  const normalizedDescription = String(description).trim();
  if (!normalizedName || normalizedName.length > 120 || normalizedName.normalize('NFKC').length > 120
      || normalizedDescription.length > 2000) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_INVALID');
  }
  const collections = await allRecords(root, 'collection');
  if (collections.some(item => collectionNameKey(item.name) === collectionNameKey(normalizedName))) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_NAME_EXISTS');
  }
  const record = {
    type: 'collection', id: `collection-${crypto.randomUUID()}`,
    name: normalizedName, description: normalizedDescription, created_at: new Date().toISOString(),
  };
  const committed = await write(root, { puts: [record] });
  return { record, committed };
}

export async function updateWorkspaceCollection(root, id, updates) {
  const collections = await allRecords(root, 'collection');
  const current = collections.find(item => item.id === id);
  if (!current) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  const name = updates?.name === undefined ? current.name : String(updates.name).trim();
  const description = updates?.description === undefined ? current.description : String(updates.description).trim();
  if (!name || name.length > 120 || name.normalize('NFKC').length > 120 || description.length > 2000) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_INVALID');
  }
  const duplicate = collections.some(item => item.id !== id
    && collectionNameKey(item.name) === collectionNameKey(name));
  if (duplicate) throw new WorkspaceError('WORKSPACE_COLLECTION_NAME_EXISTS');
  const record = { ...current, name, description, updated_at: new Date().toISOString() };
  const committed = await write(root, { puts: [record] });
  return { record, committed };
}

export async function setWorkspaceMembership(root, collectionId, keywordId, included = true) {
  if (typeof included !== 'boolean') throw new WorkspaceError('WORKSPACE_BULK_MEMBERSHIP_INVALID');
  const { collections, memberships, keywords } = await readWorkspaceCollections(root);
  if (!collections.some(item => item.id === collectionId)) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  if (!keywords.some(item => item.id === keywordId)) throw new WorkspaceError('WORKSPACE_KEYWORD_NOT_FOUND');
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${collectionId}\n${keywordId}`));
  const deterministicId = `membership-${[...new Uint8Array(digest)].slice(0, 24)
    .map(byte => byte.toString(16).padStart(2, '0')).join('')}`;
  const existingRows = memberships.filter(item => item.collection_id === collectionId && item.keyword_id === keywordId);
  if (existingRows.length > 1) throw new WorkspaceError('WORKSPACE_COLLECTION_MEMBERSHIP_CONFLICT');
  const [existing] = existingRows;
  if (included && !existing) {
    const record = { type: 'collection_membership', id: deterministicId, collection_id: collectionId,
      keyword_id: keywordId, origin: 'USER', pinned: true, added_at: new Date().toISOString() };
    return write(root, { puts: [record] });
  }
  if (included && existing) {
    if (existing.origin !== 'USER' || existing.pinned !== true) {
      return write(root, { puts: [{ ...existing, origin: 'USER', pinned: true, updated_at: new Date().toISOString() }] });
    }
  }
  if (!included && existing) return write(root, { deletes: [{ type: 'collection_membership', id: existing.id }] });
  return { unchanged: true, readback_verified: true };
}

export async function setWorkspaceMemberships(root, collectionId, keywordIds, included = true) {
  if (!Array.isArray(keywordIds) || keywordIds.length < 1 || keywordIds.length > 250
      || new Set(keywordIds).size !== keywordIds.length || typeof included !== 'boolean') {
    throw new WorkspaceError('WORKSPACE_BULK_MEMBERSHIP_INVALID');
  }
  const { collections, memberships, keywords } = await readWorkspaceCollections(root);
  if (!collections.some(item => item.id === collectionId)) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  const existingKeywordIds = new Set(keywords.map(item => item.id));
  if (keywordIds.some(id => !existingKeywordIds.has(id))) throw new WorkspaceError('WORKSPACE_KEYWORD_NOT_FOUND');
  const byCollectionKeyword = new Map(memberships.map(item => [`${item.collection_id}\u0000${item.keyword_id}`, item]));
  if (byCollectionKeyword.size !== memberships.length) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_MEMBERSHIP_CONFLICT');
  }
  const puts = [];
  const deletes = [];
  const now = new Date().toISOString();
  for (const keywordId of keywordIds) {
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${collectionId}\n${keywordId}`));
    const id = `membership-${[...new Uint8Array(digest)].slice(0, 24)
      .map(byte => byte.toString(16).padStart(2, '0')).join('')}`;
    const current = byCollectionKeyword.get(`${collectionId}\u0000${keywordId}`);
    if (included && (!current || current.origin !== 'USER' || current.pinned !== true)) {
      puts.push({ ...(current || {}), type: 'collection_membership', id: current?.id || id,
        collection_id: collectionId, keyword_id: keywordId, origin: 'USER', pinned: true,
        added_at: current?.added_at || now, ...(current ? { updated_at: now } : {}) });
    } else if (!included && current) {
      deletes.push({ type: 'collection_membership', id: current.id });
    }
  }
  if (!puts.length && !deletes.length) return { unchanged: true, readback_verified: true };
  return write(root, { puts, deletes });
}

export async function applyWorkspaceClassificationResult(root, { job, result, preview }) {
  const outcomes = result?.classification_outcomes;
  const assignments = result?.assigned;
  if (!job?.id || !Array.isArray(outcomes) || !Array.isArray(assignments)) {
    throw new WorkspaceError('AI_PREVIEW_INVALID');
  }
  const safeIds = new Set(outcomes.filter(item => item?.outcome !== 'USER_PROTECTED'
    && item?.outcome !== 'SKIPPED').map(item => item?.keyword_id));
  const [collections, keywords, memberships] = await Promise.all([
    allRecords(root, 'collection'), allRecords(root, 'keyword'), allRecords(root, 'collection_membership'),
  ]);
  const collectionIds = new Set(collections.map(item => item.id));
  const keywordIds = new Set(keywords.map(item => item.id));
  const currentByPair = new Map(memberships.map(item => [`${item.collection_id}\u0000${item.keyword_id}`, item]));
  if (currentByPair.size !== memberships.length) throw new WorkspaceError('WORKSPACE_COLLECTION_MEMBERSHIP_CONFLICT');
  const assignmentPairs = new Set();
  for (const item of assignments) {
    const pair = `${item.collection_id}\u0000${item.keyword_id}`;
    if (assignmentPairs.has(pair)) throw new WorkspaceError('AI_PREVIEW_INVALID');
    assignmentPairs.add(pair);
  }
  const targets = assignments.filter(item => {
    if (!safeIds.has(item.keyword_id)) return false;
    const current = currentByPair.get(`${item.collection_id}\u0000${item.keyword_id}`);
    return !current || (current.origin !== 'USER' && current.pinned !== true);
  });
  if (targets.some(item => !keywordIds.has(item.keyword_id) || !collectionIds.has(item.collection_id))) {
    throw new WorkspaceError('AI_INPUT_CHANGED');
  }
  const targetMemberships = new Map();
  for (const item of targets) {
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${item.collection_id}\n${item.keyword_id}`));
    const id = `membership-${[...new Uint8Array(digest)].slice(0, 24)
      .map(byte => byte.toString(16).padStart(2, '0')).join('')}`;
    const current = currentByPair.get(`${item.collection_id}\u0000${item.keyword_id}`);
    const membershipId = current?.id || id;
    targetMemberships.set(membershipId, {
      ...(current || {}), type: 'collection_membership', id: membershipId, collection_id: item.collection_id,
      keyword_id: item.keyword_id, origin: 'LOCAL_AI', pinned: false,
      score: item.score, reason: item.reason, added_at: current?.added_at || new Date().toISOString(),
    });
  }
  const deletes = memberships.filter(item => safeIds.has(item.keyword_id)
    && item.origin === 'LOCAL_AI' && item.pinned !== true && !targetMemberships.has(item.id))
    .map(item => ({ type: 'collection_membership', id: item.id }));
  const proposalRecords = (Array.isArray(preview?.proposals) ? preview.proposals : []).map((item, index) =>
    Object.fromEntries(Object.entries({
      type: 'collection_proposal', id: `proposal-${job.id}-${index}`,
      source_proposal_id: result.proposal_ids?.[index] || null, job_id: job.id,
      name: item.name, description: item.description, support_ids: item.support_ids,
      reason: item.reason, score: item.score, uncertainty: item.uncertainty,
      evidence_ids: item.evidence_ids, source_ids: item.source_ids,
      status: 'PENDING_OWNER_REVIEW', created_at: new Date().toISOString(),
    }).filter(([, value]) => value !== undefined)));
  const updatedJob = { ...job, status: 'COMPLETED', mode: 'APPLIED',
    processed: result.processed || 0, applied_at: new Date().toISOString() };
  const puts = [...targetMemberships.values(), ...proposalRecords, updatedJob];
  return write(root, { puts, deletes });
}

export async function acceptWorkspaceCollectionProposal(root, proposalId) {
  const [collections, proposals, keywords] = await Promise.all([
    allRecords(root, 'collection'), allRecords(root, 'collection_proposal'), allRecords(root, 'keyword'),
  ]);
  const proposal = proposals.find(item => item.id === proposalId);
  if (!proposal || proposal.status !== 'PENDING_OWNER_REVIEW') throw new WorkspaceError('COLLECTION_PROPOSAL_NOT_FOUND');
  const name = String(proposal.name || '').trim();
  const description = String(proposal.description || '').trim();
  const supportIds = Array.isArray(proposal.support_ids) ? [...new Set(proposal.support_ids)] : [];
  if (!name || name.length > 120 || description.length > 2000 || supportIds.length < 2
      || supportIds.some(id => !keywords.some(item => item.id === id))) {
    throw new WorkspaceError('COLLECTION_PROPOSAL_INVALID');
  }
  if (collections.some(item => collectionNameKey(item.name) === collectionNameKey(name))) {
    throw new WorkspaceError('WORKSPACE_COLLECTION_NAME_EXISTS');
  }
  const collection = { type: 'collection', id: `collection-${crypto.randomUUID()}`,
    name, description, version: 1, auto_match: false, created_at: new Date().toISOString() };
  const memberships = [];
  for (const keywordId of supportIds) {
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${collection.id}\n${keywordId}`));
    const id = `membership-${[...new Uint8Array(digest)].slice(0, 24)
      .map(byte => byte.toString(16).padStart(2, '0')).join('')}`;
    memberships.push({ type: 'collection_membership', id, collection_id: collection.id,
      keyword_id: keywordId, origin: 'USER', pinned: true, added_at: new Date().toISOString() });
  }
  const updatedProposal = { ...proposal, status: 'ACCEPTED', accepted_collection_id: collection.id,
    accepted_at: new Date().toISOString() };
  const committed = await write(root, { puts: [collection, updatedProposal, ...memberships] });
  return { collection, proposal: updatedProposal, committed };
}

export async function rejectWorkspaceCollectionProposal(root, proposalId) {
  const proposals = await allRecords(root, 'collection_proposal');
  const proposal = proposals.find(item => item.id === proposalId);
  if (!proposal || proposal.status !== 'PENDING_OWNER_REVIEW') {
    throw new WorkspaceError('COLLECTION_PROPOSAL_NOT_FOUND');
  }
  const rejected = { ...proposal, status: 'REJECTED', rejected_at: new Date().toISOString() };
  const committed = await write(root, { puts: [rejected] });
  return { proposal: rejected, committed };
}

export async function deleteWorkspaceCollection(root, id) {
  const { collections, memberships, top_hot_reports, proposals } = await readWorkspaceCollections(root);
  if (!collections.some(item => item.id === id)) throw new WorkspaceError('WORKSPACE_COLLECTION_NOT_FOUND');
  const linkedMemberships = memberships.filter(item => item.collection_id === id)
    .map(item => ({ type: 'collection_membership', id: item.id }));
  const linkedReports = top_hot_reports.filter(item => item.collection_id === id)
    .map(item => ({ type: 'collection_top_hot', id: item.id }));
  const linkedProposals = proposals.filter(item => item.accepted_collection_id === id)
    .map(item => ({ type: 'collection_proposal', id: item.id }));
  const deletes = [...linkedMemberships, ...linkedReports, ...linkedProposals, { type: 'collection', id }];
  if (deletes.length > 1000) throw new WorkspaceError('WORKSPACE_COLLECTION_DELETE_LIMIT');
  const committed = await write(root, { deletes });
  const after = await readWorkspaceCollections(root);
  if (after.collections.some(item => item.id === id)
      || after.memberships.some(item => item.collection_id === id)
      || after.top_hot_reports.some(item => item.collection_id === id)
      || after.proposals.some(item => item.accepted_collection_id === id)) {
    throw new WorkspaceError('WORKSPACE_READBACK_FAILED');
  }
  return committed;
}

export function initializeWorkspaceCollections(rootElement, getWorkspace) {
  const state = { collections: [], memberships: [], keywords: [], ai_jobs: [], proposals: [], top_hot_reports: [], algorithm_results: [], source_observations: [], selectedId: '', query: '', page: 0, sequence: 0 };
  const root = rootElement || $('#workbench-root');

  async function refresh() {
    const sequence = ++state.sequence;
    const workspace = getWorkspace();
    if (!workspace || !root) return [];
    try {
      const data = await readWorkspaceCollections(workspace.root);
      if (sequence !== state.sequence) return state.collections;
      state.collections = data.collections;
      state.memberships = data.memberships;
      state.keywords = data.keywords;
      state.ai_jobs = data.ai_jobs;
      state.proposals = data.proposals;
      state.top_hot_reports = data.top_hot_reports;
      if (!state.collections.some(item => item.id === state.selectedId)) state.selectedId = state.collections[0]?.id || '';
      root.dataset.selectedCollectionId = state.selectedId;
      render();
    } catch (error) {
      root.replaceChildren(node('p', workspaceErrorMessage(error), 'notice notice--error'));
    }
    return state.collections;
  }

  function render() {
    root.replaceChildren();
    const heading = node('h1', label('workspace.collections.title', 'Collections · local workspace'));
    const description = node('p', label('workspace.collections.description',
      'Collections and keyword memberships are saved in the selected folder. Source evidence stays attached to keyword records.'));
    const status = node('p', '', 'notice notice--info'); status.id = 'workspace-collections-status'; status.setAttribute('role', 'status');
    const form = node('form', '', 'workspace-collection-form');
    const name = node('input'); name.name = 'name'; name.required = true; name.maxLength = 120;
    name.setAttribute('aria-label', label('workspace.collections.name', 'Collection name'));
    const detail = node('input'); detail.name = 'description'; detail.maxLength = 2000;
    detail.setAttribute('aria-label', label('workspace.collections.description-field', 'Description'));
    const create = node('button', label('workspace.collections.create', 'Create Collection'), 'button button-primary');
    create.type = 'submit'; form.append(name, detail, create);
    form.addEventListener('submit', async event => {
      event.preventDefault(); create.disabled = true;
      try {
        const result = await createWorkspaceCollection(getWorkspace().root, { name: name.value, description: detail.value });
        state.selectedId = result.record.id; name.value = ''; detail.value = '';
        status.textContent = label('workspace.collections.saved', 'Collection saved and read back from the workspace.');
        await refresh();
      } catch (error) { status.textContent = workspaceErrorMessage(error); }
      finally { create.disabled = false; }
    });

    const aiPreviewButton = node('button', label('workspace.collections.ai-preview', 'AI classification preview for visible keywords'), 'button button-secondary');
    aiPreviewButton.type = 'button';
    aiPreviewButton.disabled = !state.keywords.length;
    aiPreviewButton.addEventListener('click', async () => {
      const visibleKeywords = filtered.slice(state.page * PAGE_SIZE, (state.page + 1) * PAGE_SIZE);
      if (!visibleKeywords.length || visibleKeywords.length > 200) return;
      aiPreviewButton.disabled = true;
      status.textContent = label('workspace.collections.ai-preview-running', 'Creating a bounded AI preview…');
      try {
        const workspace = getWorkspace();
        await loadWorkspaceAIContext(workspace, state, visibleKeywords.map(item => item.id));
        const body = workspaceClassificationBody(workspace,
          visibleKeywords.map(item => item.id), state);
        const requestFingerprint = await classificationFingerprint(body);
        const result = await requestJson('/api/v1/ai/classifications/reclassify', {
          method: 'POST', body,
          headers: { 'Idempotency-Key': `workspace-${workspace.workspace_id}-${requestFingerprint}` },
        });
        const jobRecord = {
          type: 'ai_job', id: result.job_id, task: 'classification', status: result.status,
          created_at: new Date().toISOString(), mode: result.mode,
          processed: result.processed || 0, workspace_id: workspace.workspace_id,
          request_fingerprint: requestFingerprint, preview_proposals: result.proposals || [],
          workspace_keyword_ids: body.keyword_ids,
        };
        await write(workspace.root, { puts: [jobRecord] });
        const savedMessage = t('workspace.collections.ai-preview-saved', {
          job_id: result.job_id, count: result.processed || 0,
        });
        await refresh();
        const refreshedStatus = $('#workspace-collections-status', root);
        if (refreshedStatus) refreshedStatus.textContent = savedMessage;
      } catch (error) {
        status.textContent = workspaceErrorMessage(error);
      } finally { aiPreviewButton.disabled = false; }
    });
    const productIdeasButton = node('button', label('workspace.collections.ai-products', 'Research product ideas from this page'), 'button button-secondary');
    productIdeasButton.type = 'button'; productIdeasButton.disabled = !state.keywords.length;
    productIdeasButton.addEventListener('click', async () => {
      const visibleKeywords = exactProductSearch.length === 1 ? exactProductSearch
        : filtered.slice(state.page * PAGE_SIZE, (state.page + 1) * PAGE_SIZE);
      if (!visibleKeywords.length) return;
      productIdeasButton.disabled = true;
      status.textContent = label('workspace.collections.ai-products-running', 'Evaluating product hypotheses from the selected evidence…');
      try {
        const workspace = getWorkspace();
        await loadWorkspaceAIContext(workspace, state, visibleKeywords.map(item => item.id));
        const body = { ...workspaceClassificationBody(workspace,
          visibleKeywords.map(item => item.id), state), research_constraints: '', regenerate: false };
        const fingerprint = await classificationFingerprint(body);
        const result = await requestJson('/api/v1/ai/recommendations', {
          method: 'POST', body,
          headers: { 'Idempotency-Key': recommendationIdempotencyKey(workspace.workspace_id, fingerprint) },
        });
        const jobRecord = {
          type: 'ai_job', id: result.job_id, task: 'recommendations', status: result.status,
          created_at: new Date().toISOString(), mode: 'RECOMMENDATIONS',
          processed: result.processed || 0, workspace_id: workspace.workspace_id,
          recommendation_count: Array.isArray(result.recommendations) ? result.recommendations.length : null,
          lineage: result.lineage && typeof result.lineage === 'object' ? result.lineage : {},
          request_fingerprint: fingerprint, workspace_keyword_ids: body.keyword_ids,
          research_constraints: body.research_constraints,
        };
        await write(workspace.root, { puts: [jobRecord] });
        const savedMessage = t('workspace.collections.ai-products-saved', {
          job_id: result.job_id, count: result.recommendations?.length || 0,
        });
        await refresh();
        const refreshedStatus = $('#workspace-collections-status', root);
        if (refreshedStatus) refreshedStatus.textContent = result.recommendations?.length
          ? savedMessage : `${savedMessage} ${recommendationAbstentionMessage(result.candidate_assessments || [])}`;
      } catch (error) { status.textContent = workspaceErrorMessage(error); }
      finally { productIdeasButton.disabled = false; }
    });

    const collectionSelect = node('select'); collectionSelect.setAttribute('aria-label', label('workspace.collections.select', 'Active Collection'));
    collectionSelect.append(new Option(label('workspace.collections.choose', 'Choose Collection'), ''));
    for (const item of [...state.collections].sort((a, b) => a.name.localeCompare(b.name))) {
      collectionSelect.append(new Option(item.name, item.id));
    }
    collectionSelect.value = state.selectedId;
    root.dataset.selectedCollectionId = state.selectedId;
    collectionSelect.addEventListener('change', () => { state.selectedId = collectionSelect.value; state.page = 0; render(); });
    const collectionActions = node('div', '', 'workspace-collection-actions');
    if (state.selectedId) {
      const selected = state.collections.find(item => item.id === state.selectedId);
      const editName = node('input'); editName.value = selected?.name || ''; editName.maxLength = 120;
      editName.setAttribute('aria-label', label('workspace.collections.rename', 'Collection name'));
      const editDescription = node('input'); editDescription.value = selected?.description || ''; editDescription.maxLength = 2000;
      editDescription.setAttribute('aria-label', label('workspace.collections.edit-description', 'Collection description'));
      const save = node('button', label('workspace.collections.save', 'Save changes'), 'button button-secondary');
      save.type = 'button'; save.addEventListener('click', async () => {
        try { await updateWorkspaceCollection(getWorkspace().root, state.selectedId, { name: editName.value, description: editDescription.value }); await refresh(); }
        catch (error) { status.textContent = workspaceErrorMessage(error); }
      });
      const remove = node('button', label('workspace.collections.delete', 'Delete Collection'), 'button button-secondary');
      remove.type = 'button'; remove.addEventListener('click', async () => {
        try { await deleteWorkspaceCollection(getWorkspace().root, state.selectedId); state.selectedId = ''; await refresh(); }
        catch (error) { status.textContent = workspaceErrorMessage(error); }
      });
      collectionActions.append(editName, editDescription, save, remove);
    }

    const search = node('input'); search.type = 'search'; search.maxLength = 120; search.value = state.query;
    search.id = 'workspace-collection-keyword-search';
    search.placeholder = label('keywords.search-placeholder', 'Search keywords');
    search.setAttribute('aria-label', label('keywords.search-label', 'Search keywords'));
    search.addEventListener('input', () => {
      const selectionStart = search.selectionStart;
      const selectionEnd = search.selectionEnd;
      state.query = search.value.trim(); state.page = 0; render();
      const replacement = $('#workspace-collection-keyword-search', root);
      replacement?.focus();
      if (replacement && Number.isInteger(selectionStart) && Number.isInteger(selectionEnd)) {
        const start = Math.min(selectionStart, replacement.value.length);
        const end = Math.min(selectionEnd, replacement.value.length);
        replacement.setSelectionRange(start, end);
      }
    });
    const currentMembers = new Set(state.memberships.filter(item => item.collection_id === state.selectedId).map(item => item.keyword_id));
    const queryKey = state.query.normalize('NFKC').toLocaleLowerCase('en-US');
    const filtered = state.keywords.filter(item => String(item.keyword || '').normalize('NFKC')
      .toLocaleLowerCase('en-US').includes(queryKey));
    const exactProductSearch = queryKey ? filtered.filter(item => String(item.keyword || '').normalize('NFKC')
      .trim().toLocaleLowerCase('en-US') === queryKey.trim()) : [];
    const page = filtered.slice(state.page * PAGE_SIZE, (state.page + 1) * PAGE_SIZE);
    const list = node('div', '', 'workspace-keyword-list');
    for (const keyword of page) {
      const row = node('label', '', 'workspace-keyword-row');
      const checkbox = node('input'); checkbox.type = 'checkbox'; checkbox.checked = currentMembers.has(keyword.id); checkbox.disabled = !state.selectedId;
      checkbox.addEventListener('change', async () => {
        checkbox.disabled = true;
        try { await setWorkspaceMembership(getWorkspace().root, state.selectedId, keyword.id, checkbox.checked); await refresh(); }
        catch (error) { checkbox.checked = !checkbox.checked; checkbox.disabled = false; status.textContent = workspaceErrorMessage(error); }
      });
      const text = node('span', keyword.keyword || keyword.id);
      const provenance = [keyword.source_id, keyword.observation_date || keyword.date].filter(Boolean).join(' · ');
      row.append(checkbox, text);
      if (provenance) row.append(node('small', provenance));
      list.append(row);
    }
    if (!page.length) list.append(node('p', state.keywords.length
      ? label('workspace.collections.no-match', 'No keywords match this search.')
      : label('workspace.collections.no-keywords', 'Import keyword records to this workspace first.')));
    const paging = node('div', '', 'workspace-collection-paging');
    const prev = node('button', label('common.previous', 'Previous'), 'button button-secondary'); prev.type = 'button'; prev.disabled = state.page === 0;
    prev.addEventListener('click', () => { state.page -= 1; render(); });
    const next = node('button', label('common.next', 'Next'), 'button button-secondary'); next.type = 'button'; next.disabled = (state.page + 1) * PAGE_SIZE >= filtered.length;
    next.addEventListener('click', () => { state.page += 1; render(); });
    const count = node('span', t('workspace.collections.count', { count: filtered.length }));
    paging.append(prev, count, next);
    const bulkActions = node('div', '', 'workspace-collection-actions');
    const bulkAdd = node('button', label('workspace.collections.bulk-add-page', 'Add this page to Collection'), 'button button-secondary');
    bulkAdd.type = 'button'; bulkAdd.disabled = !state.selectedId || !page.length;
    bulkAdd.addEventListener('click', async () => {
      bulkAdd.disabled = true;
      try {
        await setWorkspaceMemberships(getWorkspace().root, state.selectedId, page.map(item => item.id), true);
        await refresh();
      } catch (error) { status.textContent = workspaceErrorMessage(error); }
      finally { bulkAdd.disabled = false; }
    });
    const bulkRemove = node('button', label('workspace.collections.bulk-remove-page', 'Remove this page from Collection'), 'button button-secondary');
    bulkRemove.type = 'button'; bulkRemove.disabled = !state.selectedId || !page.length;
    bulkRemove.addEventListener('click', async () => {
      bulkRemove.disabled = true;
      try {
        await setWorkspaceMemberships(getWorkspace().root, state.selectedId, page.map(item => item.id), false);
        await refresh();
      } catch (error) { status.textContent = workspaceErrorMessage(error); }
      finally { bulkRemove.disabled = false; }
    });
    bulkActions.append(bulkAdd, bulkRemove);
    const topHotSection = node('section', '', 'workspace-collection-top-hot');
    topHotSection.append(node('h2', label('workbench.top-hot-title', 'Hot keywords and trends')));
    const topHotGenerate = node('button', label('workbench.top-hot-generate', 'Calculate ranking'), 'button button-secondary');
    topHotGenerate.type = 'button'; topHotGenerate.disabled = !state.selectedId;
    const topHotResults = node('div', '', 'collection-top-hot-results');
    const savedTopHot = state.top_hot_reports.filter(item => item.collection_id === state.selectedId)
      .sort((a, b) => String(b.generated_at || '').localeCompare(String(a.generated_at || '')))[0];
    if (!savedTopHot) {
      topHotResults.append(node('p', label('workbench.top-hot-not-generated', 'No saved ranking yet. Calculate one to create a snapshot.')));
    } else {
      const report = savedTopHot.result || {};
      topHotResults.append(node('p', report.status === 'AVAILABLE'
        ? t('workbench.top-hot-support', { count: number(report.counts?.rankable_keywords || 0) })
        : label('workbench.top-hot-insufficient', 'There is not enough comparable data to rank this Collection.')));
      topHotResults.append(node('p', label('workbench.top-hot-limit',
        'Ranks compare only matching source metrics and do not establish growth.')));
      const addCohorts = (title, cohorts, valueText) => {
        for (const cohort of Array.isArray(cohorts) ? cohorts : []) {
          const scope = cohort.scope || {};
          const panel = node('section', '', 'collection-top-hot-cohort');
          panel.append(node('h3', [title, scope.source_id, scope.data_mode, scope.metric, scope.unit,
            scope.observation_date || scope.observation_week].filter(Boolean).join(' · ')));
          const items = Array.isArray(cohort.items) ? cohort.items : [];
          if (!items.length) panel.append(node('p', cohort.status || 'INSUFFICIENT_COMPARABLE_SUPPORT'));
          else {
            const list = node('ol');
            for (const result of items) {
              const line = node('li', `${result.keyword || result.keyword_id} · ${valueText(result)}`);
              list.append(line);
            }
            panel.append(list);
          }
          topHotResults.append(panel);
        }
      };
      addCohorts('Volume', report.cohorts, item => `${item.observed_value} ${item.unit || ''}`);
      addCohorts('Hot', report.hot_cohorts, item => `${item.hot_status || ''} · ${item.trend_score ?? ''}`);
      addCohorts('Trend', report.trend_cohorts, item => `${item.state || ''} · ${item.trend_score ?? ''}`);
    }
    topHotGenerate.addEventListener('click', async () => {
      topHotGenerate.disabled = true;
      status.textContent = label('workbench.top-hot-calculating', 'Calculating comparable rankings…');
      try {
        await generateWorkspaceCollectionTopHot(getWorkspace().root, state.selectedId);
        await refresh();
      } catch (error) { status.textContent = workspaceErrorMessage(error); }
      finally { topHotGenerate.disabled = false; }
    });
    topHotSection.append(topHotGenerate, topHotResults);
    const jobsSection = node('section', '', 'workspace-ai-jobs');
    jobsSection.append(node('h2', label('workspace.collections.ai-jobs', 'AI classification jobs')));
    const jobsList = node('ul');
    const jobs = [...state.ai_jobs].sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || ''))).slice(0, 10);
    if (!jobs.length) jobsList.append(node('li', label('workspace.collections.ai-jobs-empty', 'No AI jobs saved in this workspace yet.')));
    for (const job of jobs) {
      const item = node('li');
      const jobStatus = node('span', `${job.status || 'UNKNOWN'} · ${job.id}`);
      const check = node('button', label('workspace.collections.ai-job-check', 'Check status'), 'button button-secondary');
      check.type = 'button';
      check.addEventListener('click', async () => {
        check.disabled = true;
        try {
          const workspace = getWorkspace();
          assertWorkspaceAIJobScope(workspace, job);
          const detail = await requestJson(`/api/v1/ai/jobs/${encodeURIComponent(job.id)}`);
          jobStatus.textContent = t('workspace.collections.ai-job-summary', {
            status: detail.status,
            processed: detail.progress?.processed || 0,
            total: detail.progress?.total || 0,
            assigned: detail.result_summary?.assigned_count || 0,
            proposals: detail.result_summary?.proposal_count || 0,
          });
          const latest = mergeWorkspaceAIJobProgress(job, detail);
          await write(workspace.root, { puts: [latest] });
          item.querySelector('[data-ai-output-error]')?.remove();
          const validationMessage = recommendationValidationMessage(
            detail.validation_diagnostics || detail.report_result?.validation_diagnostics,
          );
          if (validationMessage) {
            const diagnostic = node('p', validationMessage, 'notice notice--error');
            diagnostic.dataset.aiOutputError = 'true';
            item.append(diagnostic);
          }
          if (job.task === 'recommendations') {
            item.querySelectorAll('[data-save-idea]').forEach(button => button.remove());
            const recommendations = Array.isArray(detail.report_result?.recommendations)
              ? detail.report_result.recommendations : [];
            item.querySelector('[data-recommendation-abstention]')?.remove();
            if (!recommendations.length) {
              const reason = recommendationAbstentionMessage(
                detail.report_result?.candidate_assessments || [],
              );
              if (reason) {
                const explanation = node('p', reason, 'notice notice--info');
                explanation.dataset.recommendationAbstention = 'true';
                item.append(explanation);
              }
            }
            recommendations.forEach((recommendation, recommendationIndex) => {
              const save = node('button', label('workspace.collections.ai-product-save', 'Save this Product Idea'), 'button button-secondary');
              save.type = 'button'; save.dataset.saveIdea = 'true';
              save.addEventListener('click', async () => {
                save.disabled = true;
                try {
                  await saveWorkspaceProductRecommendation(getWorkspace().root, {
                    recommendation, lineage: detail.lineage || {}, source_job_id: job.id, recommendation_index: recommendationIndex,
                  });
                  status.textContent = label('workspace.collections.ai-product-saved', 'Product Idea saved and read back from the workspace.');
                } catch (error) { status.textContent = workspaceErrorMessage(error); }
                finally { save.disabled = false; }
              });
              item.append(save);
            });
          }
          if (detail.can_resume && !item.querySelector('[data-resume]')) {
            const resume = node('button', label('workspace.collections.ai-job-resume', 'Resume'), 'button button-secondary');
            resume.type = 'button'; resume.dataset.resume = 'true';
            resume.addEventListener('click', async () => {
              resume.disabled = true;
              try {
                const workspace = getWorkspace();
                assertWorkspaceAIJobScope(workspace, job);
                await loadWorkspaceAIContext(workspace, state, job.workspace_keyword_ids);
                const body = workspaceClassificationBody(workspace, job.workspace_keyword_ids, state);
                if (job.task === 'recommendations') {
                  body.research_constraints = job.research_constraints || '';
                  body.regenerate = true;
                }
                const result = await requestJson(`/api/v1/ai/jobs/${encodeURIComponent(job.id)}/resume`, {
                  method: 'POST', body,
                });
                const resumed = { ...mergeWorkspaceAIJobProgress(job, result),
                  preview_proposals: result.proposals || job.preview_proposals || [] };
                await write(workspace.root, { puts: [resumed] });
                jobStatus.textContent = t('workspace.collections.ai-job-summary', {
                  status: result.status, processed: result.processed || 0,
                  total: job.workspace_keyword_ids.length,
                  assigned: result.assigned?.length || 0, proposals: result.proposal_ids?.length || 0,
                });
                if (!canResumeWorkspaceAIJob(result.status)) resume.remove();
              } catch (error) { status.textContent = workspaceErrorMessage(error); }
              finally { resume.disabled = false; }
            });
            item.append(resume);
          }
          if ((detail.can_apply || detail.apply_result?.mode === 'APPLIED')
              && !item.querySelector('[data-apply]')) {
            const apply = node('button', label('workspace.collections.ai-job-apply', 'Apply preview'), 'button button-secondary');
            apply.type = 'button'; apply.dataset.apply = 'true';
            apply.addEventListener('click', async () => {
              apply.disabled = true;
              try {
                const workspace = getWorkspace();
                assertWorkspaceAIJobScope(workspace, job);
                await loadWorkspaceAIContext(workspace, state, job.workspace_keyword_ids);
                const body = workspaceClassificationBody(workspace, job.workspace_keyword_ids, state);
                if (await classificationFingerprint(body) !== job.request_fingerprint) {
                  throw new WorkspaceError('AI_INPUT_CHANGED');
                }
                const applied = await requestJson(`/api/v1/ai/jobs/${encodeURIComponent(job.id)}/apply-preview`, {
                  method: 'POST', body,
                });
                await applyWorkspaceClassificationResult(workspace.root, {
                  job: { ...job, status: 'COMPLETED', mode: 'APPLIED' }, result: applied,
                  preview: detail.preview_result || { proposals: job.preview_proposals || [] },
                });
                status.textContent = label('workspace.collections.ai-job-applied', 'AI preview applied and read back from the workspace.');
                await refresh();
              } catch (error) { status.textContent = workspaceErrorMessage(error); }
              finally { apply.disabled = false; }
            });
            item.append(apply);
          }
        } catch (error) { status.textContent = workspaceErrorMessage(error); }
        finally { check.disabled = false; }
      });
      item.append(jobStatus, check); jobsList.append(item);
    }
    jobsSection.append(jobsList);
    const proposalsSection = node('section', '', 'workspace-collection-proposals');
    proposalsSection.append(node('h2', label('workspace.collections.proposals', 'AI collection proposals')));
    const proposalsList = node('ul');
    const pendingProposals = state.proposals.filter(item => item.status === 'PENDING_OWNER_REVIEW').slice(0, 50);
    if (!pendingProposals.length) proposalsList.append(node('li', label('workspace.collections.proposals-empty', 'No collection proposals need review.')));
    for (const proposal of pendingProposals) {
      const item = node('li');
      item.append(node('span', `${proposal.name || ''} · ${(proposal.support_ids || []).length}`));
      const accept = node('button', label('workspace.collections.proposal-accept', 'Accept proposal'), 'button button-secondary');
      accept.type = 'button';
      accept.addEventListener('click', async () => {
        accept.disabled = true;
        try {
          const accepted = await acceptWorkspaceCollectionProposal(getWorkspace().root, proposal.id);
          state.selectedId = accepted.collection.id;
          status.textContent = label('workspace.collections.proposal-accepted', 'Proposal accepted and saved to the workspace.');
          await refresh();
        } catch (error) { status.textContent = workspaceErrorMessage(error); }
        finally { accept.disabled = false; }
      });
      const reject = node('button', label('workspace.collections.proposal-reject', 'Dismiss proposal'), 'button button-secondary');
      reject.type = 'button';
      reject.addEventListener('click', async () => {
        reject.disabled = true;
        try {
          await rejectWorkspaceCollectionProposal(getWorkspace().root, proposal.id);
          status.textContent = label('workspace.collections.proposal-rejected', 'Proposal dismissed and saved to the workspace.');
          await refresh();
        } catch (error) { status.textContent = workspaceErrorMessage(error); }
        finally { reject.disabled = false; }
      });
      item.append(accept, reject); proposalsList.append(item);
    }
    proposalsSection.append(proposalsList);
    root.append(heading, description, status, form, collectionSelect, collectionActions,
      aiPreviewButton, productIdeasButton, search, list, paging, bulkActions,
      topHotSection, jobsSection, proposalsSection);
  }

  document.addEventListener('trendscout:locale', () => { if (getWorkspace()) render(); });
  return { refresh, items: () => state.collections };
}
