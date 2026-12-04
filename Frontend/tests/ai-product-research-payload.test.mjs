import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const aiUrl = new URL('../public/modules/ai-ui.js', import.meta.url);
const libraryUrl = new URL('../public/modules/product-library.js', import.meta.url);
const reportsUrl = new URL('../public/modules/reports.js', import.meta.url);
const htmlUrl = new URL('../public/index.html', import.meta.url);

test('product recommendations use selected saved signals and expose supporting evidence', async () => {
  const [ai, library, reports, html] = await Promise.all([
    readFile(aiUrl, 'utf8'), readFile(libraryUrl, 'utf8'),
    readFile(reportsUrl, 'utf8'), readFile(htmlUrl, 'utf8'),
  ]);
  assert.match(ai, /requestJson\('\/api\/v1\/ai\/recommendations'/);
  assert.match(ai, /body: \{ keyword_ids: ids, regenerate:/);
  assert.match(ai, /recommendation\.supporting_evidence_ids/);
  assert.match(ai, /Related keywords/);
  assert.match(ai, /ai\.products\.evidence/);
  assert.match(ai, /addSaveToLibraryAction/);
  assert.match(html, /data-view="products"/);
  assert.doesNotMatch(html, /data-view="research"|id="research-form"/);
  assert.doesNotMatch(ai, /buildResearchPayload|saveResearchRecord|\/api\/v1\/research/);
  assert.doesNotMatch(html, /id="product-library-status"/);
  assert.doesNotMatch(html, /id="product-library-(category|industry|collection|created-from|created-to|updated-from|updated-to)"/);
  assert.doesNotMatch(library, /statusValues|#product-library-status['"]|params\.set\('(created_from|updated_from|status|industry)'/);
  assert.match(library, /async function patchIdea\(item, updates, statusNode\)/);
  assert.match(library, /appendOpportunityAssessment\(summary, item\.recommendation\?\.opportunity_assessment\)/);
  assert.match(library, /reports\.trend-results/);
  assert.match(library, /product-library\.review-status[\s\S]*?status: item\.status/);
  assert.match(reports, /job\.report_result\?\.candidate_assessments/);
  assert.match(reports, /job\.report_result\?\.evidence_scope/);
  assert.match(reports, /recommendation\.opportunity_assessment/);
  assert.match(reports, /reports\.trend-results/);
  assert.match(reports, /reports\.ip-trademark-risks/);
});
