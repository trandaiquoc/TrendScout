import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { workspaceRecommendationBody } from '../public/modules/workspace-collections.js';

const aiUrl = new URL('../public/modules/ai-ui.js', import.meta.url);
const libraryUrl = new URL('../public/modules/product-library.js', import.meta.url);
const reportsUrl = new URL('../public/modules/reports.js', import.meta.url);
const htmlUrl = new URL('../public/index.html', import.meta.url);
const englishUrl = new URL('../public/modules/i18n/en.js', import.meta.url);
const vietnameseUrl = new URL('../public/modules/i18n/vi.js', import.meta.url);

test('product recommendations use selected saved signals and expose supporting evidence', async () => {
  const [ai, library, reports, html, english, vietnamese] = await Promise.all([
    readFile(aiUrl, 'utf8'), readFile(libraryUrl, 'utf8'),
    readFile(reportsUrl, 'utf8'), readFile(htmlUrl, 'utf8'),
    readFile(englishUrl, 'utf8'), readFile(vietnameseUrl, 'utf8'),
  ]);
  assert.match(ai, /requestJson\('\/api\/v1\/ai\/recommendations'/);
  assert.match(ai, /workspaceRecommendationBody\(workspace, ids, state\)/);
  assert.match(ai, /const \{ state \} = await getProductWorkspaceState\(\)/);
  assert.match(ai, /const membershipIds = collectionId \? new Set\(state\.memberships/);
  assert.doesNotMatch(ai, /queryWorkspaceKeywords\(workspace\.root/);
  assert.match(ai, /loadWorkspaceAIContext\(workspace, state, ids\)/);
  assert.match(ai, /saveWorkspaceProductRecommendation\(workspace\.root/);
  assert.match(ai, /MAX_PRODUCT_RECOMMENDATION_BATCH = 10/);
  assert.doesNotMatch(ai, /\/api\/v1\/datasets\/latest\/keywords/);
  assert.doesNotMatch(ai, /getJson\('\/api\/v1\/collections'/);
  assert.match(ai, /recommendation\.supporting_evidence_ids/);
  assert.match(ai, /recommendation\.consumer_use_case_hypothesis/);
  assert.match(ai, /recommendation\.commercial_opportunity_hypothesis/);
  assert.match(ai, /ai\.products\.use-case-hypothesis/);
  assert.match(ai, /ai\.products\.commercial-hypothesis/);
  assert.match(ai, /Related keywords/);
  assert.match(ai, /ai\.products\.evidence/);
  assert.match(ai, /addSaveToLibraryAction/);
  assert.match(ai, /const visible = rows\.slice\(0, 5\)/);
  assert.match(ai, /rows\.slice\(visible\.length\)/);
  assert.match(ai, /ai\.products\.show-remaining-items/);
  assert.match(html, /data-view="products"/);
  assert.doesNotMatch(html, /data-view="research"|id="research-form"/);
  assert.doesNotMatch(ai, /buildResearchPayload|saveResearchRecord|\/api\/v1\/research/);
  assert.doesNotMatch(html, /id="product-library-status"/);
  assert.doesNotMatch(html, /id="product-library-(category|industry|collection|created-from|created-to|updated-from|updated-to)"/);
  assert.doesNotMatch(library, /statusValues|#product-library-status['"]|params\.set\('(created_from|updated_from|status|industry)'/);
  assert.match(library, /async function patchIdea\(item, updates, statusNode\)/);
  assert.match(library, /appendOpportunityAssessment\(summary, item\.recommendation\?\.opportunity_assessment\)/);
  assert.match(library, /assessment\.consumer_use_case_hypothesis/);
  assert.match(library, /assessment\.commercial_opportunity_hypothesis/);
  assert.match(library, /item\.lineage && typeof item\.lineage/);
  assert.match(library, /lineage\.prompt_version/);
  assert.match(library, /lineage\.transfer_policy_version/);
  assert.match(library, /product-library\.analysis-lineage/);
  assert.match(english, /"product-library\.analysis-lineage"/);
  assert.match(vietnamese, /"product-library\.analysis-lineage"/);
  assert.match(library, /reports\.trend-results/);
  assert.match(library, /product-library\.review-status[\s\S]*?status: item\.status/);
  assert.match(reports, /job\.report_result\?\.candidate_assessments/);
  assert.match(reports, /job\.report_result\?\.evidence_scope/);
  assert.match(reports, /candidate\.product_analysis_eligible === true/);
  assert.match(reports, /candidate\.analysis_reason_code/);
  assert.match(reports, /candidate\.opportunity_type/);
  assert.match(reports, /candidate\.indirect_opportunity_type/);
  assert.match(english, /"reports\.opportunity-type"/);
  assert.match(vietnamese, /"reports\.opportunity-type"/);
  assert.match(reports, /reports\.analysis-eligible/);
  assert.match(reports, /reports\.analysis-blocked/);
  assert.match(english, /"reports\.analysis-eligible"/);
  assert.match(english, /"reports\.analysis-blocked"/);
  assert.match(vietnamese, /"reports\.analysis-eligible"/);
  assert.match(vietnamese, /"reports\.analysis-blocked"/);
  assert.match(english, /"reports\.use-case-hypothesis"/);
  assert.match(english, /"reports\.commercial-hypothesis"/);
  assert.match(vietnamese, /"reports\.use-case-hypothesis"/);
  assert.match(vietnamese, /"reports\.commercial-hypothesis"/);
  assert.match(reports, /recommendation\.opportunity_assessment/);
  assert.match(reports, /assessment\.consumer_use_case_hypothesis/);
  assert.match(reports, /assessment\.commercial_opportunity_hypothesis/);
  assert.match(reports, /reports\.trend-results/);
  assert.match(reports, /reports\.ip-trademark-risks/);
  assert.match(reports, /rows\.slice\(0, 5\)/);
  assert.match(reports, /rows\.slice\(5\)/);
  assert.match(english, /"ai\.products\.show-remaining-items": "Show \{count\} more items"/);
  assert.match(vietnamese, /"ai\.products\.show-remaining-items": "Xem thêm \{count\} mục"/);
});

test('product recommendation context projects large source records into a bounded evidence payload', () => {
  const workspace = { workspace_id: 'w'.repeat(32) };
  const keyword = { type: 'keyword', id: 'keyword-one', keyword: 'bamboo desk lamp', source_id: 'google_trends_bulk',
    data_mode: 'LIVE', collected_at: '2026-12-16T00:00:00Z', observation_date: '2026-12-13',
    geography: 'US', source_snapshot_id: 'snapshot-one', evidence: { provider_record: {
      fetched_at: '2026-12-16T00:00:00Z', provider_data_at: '2026-12-13T00:00:00Z',
      google_trends_datasets: { current_dma_observations: Array(210).fill({ dma_name: 'large provider payload' }) },
    } } };
  const state = { keywords: [keyword], memberships: [], collections: [], algorithm_results: [],
    source_observations: [{ type: 'source_observation', id: 'obs-one', keyword_id: keyword.id,
      source_id: keyword.source_id, data_mode: 'LIVE', collected_at: keyword.collected_at,
      observation_date: keyword.observation_date, geography: 'US', metric: 'relative_search_interest',
      unit: 'index_0_100', oversized_provider_payload: 'x'.repeat(120000) }] };
  const body = workspaceRecommendationBody(workspace, [keyword.id], state);
  const encoded = JSON.stringify(body);
  assert.ok(encoded.length < 5000);
  assert.equal(body.keywords[0].source_observations.length, 1);
  assert.equal(body.keywords[0].source_observations[0].id, 'obs-one');
  assert.equal(body.keywords[0].evidence.provider_record.provider_data_at, '2026-12-13T00:00:00Z');
  assert.equal(body.keywords[0].evidence.provider_record.google_trends_datasets, undefined);
  assert.equal(encoded.includes('oversized_provider_payload'), false);
});
