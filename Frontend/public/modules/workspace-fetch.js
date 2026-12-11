import { requestJson } from './api.js';
import { WorkspaceError, commitWorkspaceRecords } from './workspace-storage.js';
import { getLocale } from './i18n.js';

export async function fetchWikimediaIntoWorkspace(root, observationDate) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(observationDate))) {
    throw new WorkspaceError('WORKSPACE_FETCH_DATE_INVALID');
  }
  const result = await requestJson('/api/v1/stateless/sources/wikimedia/daily', {
    method: 'POST', body: { observation_date: observationDate }, locale: getLocale(), timeoutMs: 55_000,
  });
  if (!result || !['LIVE', 'SYNTHETIC'].includes(result.data_mode)
      || !result.fetch_run || !result.source_snapshot
      || !Array.isArray(result.keywords) || !Array.isArray(result.source_observations)) {
    throw new WorkspaceError('WORKSPACE_FETCH_RESPONSE_INVALID');
  }
  if (result.fetch_run.data_mode !== result.data_mode
      || result.source_snapshot.data_mode !== result.data_mode) {
    throw new WorkspaceError('WORKSPACE_FETCH_SCOPE_MISMATCH');
  }
  const records = [result.fetch_run, result.source_snapshot, ...result.keywords, ...result.source_observations];
  const committed = await commitWorkspaceRecords(root, {
    puts: records, operation_id: crypto.randomUUID().replaceAll('-', ''),
  });
  if (!committed.readback_verified) throw new WorkspaceError('WORKSPACE_READBACK_FAILED');
  return {
    status: result.status,
    data_mode: result.data_mode,
    observation_date: observationDate,
    keyword_count: result.keywords.length,
    snapshot: result.source_snapshot,
    committed,
  };
}
