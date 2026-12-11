import { requestJson } from './api.js';
import { importWorkspaceRecords } from './workspace-transfer.js';
import { WorkspaceError, queryWorkspaceRecords } from './workspace-storage.js';

const MAX_CSV_BYTES = 1_000_000;
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

export function looksLikeOfficialYoutubeTrendsCsv(text) {
  return /(?:^|\r?\n)TOP\s*(?:\r?\n)/i.test(text)
    && /(?:^|\r?\n)RISING\s*(?:\r?\n)/i.test(text);
}

export async function importOfficialYoutubeTrendsCsv(root, file, scope, {
  locale = 'vi', now = () => new Date(), request = requestJson,
  persist = importWorkspaceRecords, query = queryWorkspaceRecords, cryptoImpl = globalThis.crypto,
} = {}) {
  if (!file || !Number.isInteger(file.size) || file.size < 1 || file.size > MAX_CSV_BYTES) {
    throw new WorkspaceError('IMPORT_FILE_SIZE_INVALID');
  }
  if (!scope || !ISO_DAY.test(scope.period_start || '') || !ISO_DAY.test(scope.period_end || '')
      || !['unknown', 'English requested; provider language unfiltered'].includes(scope.language_scope)) {
    throw new WorkspaceError('YOUTUBE_IMPORT_SCOPE_INVALID');
  }
  let csv_text;
  try { csv_text = await file.text(); }
  catch (_) { throw new WorkspaceError('IMPORT_ENCODING_INVALID'); }
  if (!looksLikeOfficialYoutubeTrendsCsv(csv_text)) throw new WorkspaceError('YOUTUBE_IMPORT_FORMAT_INVALID');
  const parsed = await request('/api/v1/stateless/imports/youtube-trends-csv', {
    method: 'POST',
    body: {
      csv_text,
      period_start: scope.period_start,
      period_end: scope.period_end,
      language_scope: scope.language_scope,
    },
    locale,
  });
  if (parsed?.status !== 'PARSED' || parsed?.storage !== 'NONE'
      || parsed?.delivery_mode !== 'OFFICIAL_CSV_IMPORT' || parsed?.automatic_fetch !== false
      || !Array.isArray(parsed.records) || parsed.records.length !== parsed.query_count
      || !/^[a-f0-9]{64}$/.test(parsed.csv_sha256 || '')) {
    throw new WorkspaceError('YOUTUBE_IMPORT_OUTPUT_INVALID');
  }
  const importIdentity = `${parsed.csv_sha256}:${scope.period_start}:${scope.period_end}:${scope.language_scope}`;
  const importDigest = await cryptoImpl.subtle.digest('SHA-256', new TextEncoder().encode(importIdentity));
  const importId = [...new Uint8Array(importDigest)].slice(0, 16)
    .map(byte => byte.toString(16).padStart(2, '0')).join('');
  let existingImport = null;
  let after_id = null;
  do {
    const page = await query(root, { type: 'youtube_import', limit: 500, after_id, cryptoImpl });
    existingImport = page.items.find(record => record.id === importId) || existingImport;
    after_id = page.next_after_id;
  } while (after_id !== null && !existingImport);
  const importedAt = existingImport?.imported_at || now().toISOString();
  const keywordRecords = parsed.records.map(record => ({
    type: 'keyword',
    id: `youtube-${record.id}`,
    keyword: record.keyword,
    source_id: record.source_id,
    provider_id: record.provider_id,
    property: record.property,
    geography: record.geography,
    language_scope: record.language_scope,
    observation_period: record.observation_period,
    observation_date: record.observation_date,
    data_mode: 'LIVE',
    delivery_state: 'IMPORTED',
    delivery_mode: record.delivery_mode,
    automatic_fetch: false,
    csv_sha256: record.csv_sha256,
    source_url: record.source_url,
    evidence: {
      top: record.top,
      rising: record.rising,
      trend_analysis: record.trend_analysis,
      metric_definitions: record.metric_definitions,
    },
  }));
  const records = [
    ...parsed.records,
    ...keywordRecords,
    {
      type: 'youtube_import',
      id: importId,
      source_id: parsed.source_id,
      provider_id: parsed.provider_id,
      property: parsed.property,
      geography: parsed.geography,
      language_scope: parsed.language_scope,
      observation_period: parsed.observation_period,
      delivery_state: 'IMPORTED',
      delivery_mode: parsed.delivery_mode,
      automatic_fetch: false,
      csv_sha256: parsed.csv_sha256,
      query_count: parsed.query_count,
      top_row_count: parsed.top_row_count,
      rising_row_count: parsed.rising_row_count,
      imported_at: importedAt,
      query_record_ids: parsed.records.map(record => record.id),
      keyword_record_ids: keywordRecords.map(record => record.id),
    },
  ];
  const persisted = await persist(root, {
    records,
    duplicate_count: 0,
    file_sha256: parsed.csv_sha256,
    format: 'OFFICIAL_YOUTUBE_TRENDS_CSV',
  });
  if (!persisted.readback_verified
      || persisted.imported_count + persisted.unchanged_count !== records.length) {
    throw new WorkspaceError('YOUTUBE_IMPORT_READBACK_FAILED');
  }
  return { parsed, persisted, imported_at: importedAt, import_id: importId };
}
