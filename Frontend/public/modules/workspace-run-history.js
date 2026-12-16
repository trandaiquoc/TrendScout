import { createWorkspaceRecordReader } from './workspace-storage.js';
import { WorkspaceError } from './workspace-storage.js';

const MAX_RUN_DETAIL_OBSERVATIONS = 500;

async function all(reader, type) {
  const result = [];
  for await (const page of reader.iterate(type, { page_size: 1000 })) {
    result.push(...page.items);
  }
  return result;
}

export async function listWorkspaceRunHistory(root, { query = '', status = '', offset = 0, limit = 20 } = {}) {
  const normalized = String(query).trim().toLocaleLowerCase();
  const wantedStatus = String(status).trim().toUpperCase();
  const reader = await createWorkspaceRecordReader(root);
  let items = (await all(reader, 'fetch_run')).filter(run => {
    if (wantedStatus && String(run.outcome_status || run.status || '').toUpperCase() !== wantedStatus) return false;
    const haystack = [run.fetch_id, run.id, run.observation_date, ...(run.sources || [])].join(' ').toLocaleLowerCase();
    return !normalized || haystack.includes(normalized);
  });
  items.sort((a, b) => String(b.run_at || b.completed_at || '').localeCompare(String(a.run_at || a.completed_at || ''))
    || String(b.fetch_id || b.id).localeCompare(String(a.fetch_id || a.id)));
  const total = items.length;
  const pageLimit = Number.isInteger(limit) && limit > 0 && limit <= 100 ? limit : 20;
  const start = Number.isInteger(offset) && offset >= 0 ? Math.min(offset, total) : 0;
  items = items.slice(start, start + pageLimit);
  return { items, total, next_offset: start + items.length < total ? start + items.length : null };
}

export async function readWorkspaceRunDetail(root, fetchId) {
  const reader = await createWorkspaceRecordReader(root);
  const [runs, snapshots] = await Promise.all([
    all(reader, 'fetch_run'), all(reader, 'source_snapshot'),
  ]);
  const run = runs.find(item => (item.fetch_id || item.id) === fetchId);
  if (!run) throw new WorkspaceError('WORKSPACE_FETCH_RUN_NOT_FOUND');
  const observationsBounded = reader.count('source_observation') <= MAX_RUN_DETAIL_OBSERVATIONS;
  const observations = observationsBounded
    ? await reader.findByFetchId(fetchId, { page_size: 500 }) : [];
  const snapshotIds = new Set(Array.isArray(run.source_snapshot_ids) ? run.source_snapshot_ids : []);
  return {
    ...run,
    provider_record_count: run.received_record_count ?? run.available ?? null,
    source_snapshots: snapshots.filter(item => snapshotIds.has(item.id)),
    source_observations: observations.filter(item => item.fetch_id === fetchId),
    source_observations_status: observationsBounded ? 'LOADED' : 'OMITTED_WORKSPACE_LIMIT',
  };
}
