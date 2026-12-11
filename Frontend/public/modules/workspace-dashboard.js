import { WorkspaceError, queryWorkspaceRecords } from './workspace-storage.js';

const MAX_RECORDS = 5000;

async function readAll(root, type) {
  const items = [];
  let after_id = null;
  do {
    const page = await queryWorkspaceRecords(root, { type, limit: 500, after_id });
    items.push(...page.items);
    if (items.length > MAX_RECORDS) throw new WorkspaceError('WORKSPACE_QUERY_LIMIT');
    after_id = page.next_after_id;
  } while (after_id !== null);
  return items;
}

export async function summarizeWorkspace(root) {
  const [keywords, collections, memberships, productIdeas, algorithmResults, reports, imports] = await Promise.all([
    readAll(root, 'keyword'),
    readAll(root, 'collection'),
    readAll(root, 'collection_membership'),
    readAll(root, 'product_idea'),
    readAll(root, 'algorithm_result'),
    readAll(root, 'report'),
    readAll(root, 'youtube_import'),
  ]);
  const sourceCounts = new Map();
  for (const record of keywords) {
    const source = typeof record.source_id === 'string' && record.source_id.trim()
      ? record.source_id : 'UNKNOWN_SOURCE';
    sourceCounts.set(source, (sourceCounts.get(source) || 0) + 1);
  }
  return {
    keyword_count: keywords.length,
    collection_count: collections.length,
    membership_count: memberships.length,
    product_idea_count: productIdeas.length,
    algorithm_result_count: algorithmResults.length,
    report_count: reports.length,
    youtube_import_count: imports.length,
    source_counts: [...sourceCounts.entries()]
      .map(([source_id, records]) => ({ source_id, records }))
      .sort((a, b) => a.source_id.localeCompare(b.source_id)),
    keywords,
    collections,
    memberships,
    product_ideas: productIdeas,
  };
}
