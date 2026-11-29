import test from 'node:test';
import assert from 'node:assert/strict';
import { buildResearchPayload } from '../public/modules/ai-ui.js';

test('maps one linked keyword and recommendation evidence into an editable research draft', () => {
  const keywords = new Map([['a1', { name: 'portable espresso maker' }]]);
  const payload = buildResearchPayload({
    product_name: 'Compact espresso travel kit',
    product_category: 'Coffee accessories',
    consumer_segment: 'Frequent travelers',
    related_keyword_ids: ['a1', 'a1'],
    why_this_product: ['A saved signal may support this idea.'],
    seasonality: 'Travel season',
    possible_materials: ['Steel', 'Food-safe silicone'],
    manufacturing_considerations: 'Verify pressure safety.',
    export_considerations: 'Check applicable import requirements.',
    competition_risks: ['Crowded category'],
    ip_risks: ['Review existing patents'],
    regulatory_risks: ['Confirm food-contact rules'],
    uncertainty: 'No purchase-intent evidence',
    research_steps: ['Interview target users'],
    target_market: 'US travel accessories',
  }, ['Wikimedia · pageviews · US · 2026-11-27'], keywords, {
    productIdeaId: 'a'.repeat(32), collectionIds: ['collection-a', 'collection-a', '../unsafe'],
  });

  assert.equal(payload.keyword_id, 'a1');
  assert.equal(payload.subject, 'Compact espresso travel kit');
  assert.equal(payload.product_category, 'Coffee accessories');
  assert.equal(payload.niche, 'Frequent travelers');
  assert.match(payload.hypothesis, /Travel season/);
  assert.match(payload.hypothesis, /Food-safe silicone/);
  assert.match(payload.market_evidence, /portable espresso maker/);
  assert.match(payload.market_evidence, /pageviews/);
  assert.equal(payload.competitor_notes, 'Crowded category');
  assert.equal(payload.ip_notes, 'Review existing patents');
  assert.match(payload.risk_notes, /No purchase-intent evidence/);
  assert.match(payload.risk_notes, /food-contact rules/);
  assert.equal(payload.product_idea_id, 'a'.repeat(32));
  assert.deepEqual(payload.collection_ids, ['collection-a']);
  assert.match(payload.findings, /Materials: Steel\nFood-safe silicone/);
  assert.match(payload.findings, /Manufacturing considerations: Verify pressure safety\./);
  assert.match(payload.findings, /Export considerations: Check applicable import requirements\./);
  assert.match(payload.findings, /Interview target users/);
  assert.equal(payload.status, 'DRAFT');
});

test('keeps multi-keyword provenance in the evidence notes without inventing a single relationship', () => {
  const keywords = new Map([
    ['a1', { name: 'travel mug' }],
    ['b2', { name: 'coffee grinder' }],
  ]);
  const payload = buildResearchPayload({
    product_name: 'Coffee travel organizer',
    related_keyword_ids: ['a1', 'b2', '../unsafe'],
    why_this_product: 'Two saved signals suggest a research question.',
  }, [], keywords);

  assert.equal(payload.keyword_id, null);
  assert.match(payload.market_evidence, /travel mug, coffee grinder/);
  assert.doesNotMatch(payload.market_evidence, /unsafe/);
});

test('preserves opaque project keyword IDs when the selected keyword is known', () => {
  const keywordId = 'g7-browser-keyword';
  const keywords = new Map([[keywordId, { name: 'Browser workflow topic' }]]);
  const payload = buildResearchPayload({
    product_name: 'Evidence based product idea',
    related_keyword_ids: [keywordId],
    why_this_product: 'A synthetic linked keyword supports a research question.',
  }, [], keywords);

  assert.equal(payload.keyword_id, keywordId);
  assert.match(payload.market_evidence, /Browser workflow topic/);
});

test('rejects a recommendation without a usable title or rationale and respects Research field limits', () => {
  assert.equal(buildResearchPayload({ product_name: 'A title only' }), null);
  assert.equal(buildResearchPayload({ why_this_product: 'A rationale only' }), null);

  const payload = buildResearchPayload({
    product_name: 'T'.repeat(300),
    why_this_product: 'R'.repeat(2500),
    product_category: 'C'.repeat(200),
    consumer_segment: 'N'.repeat(200),
    ip_risks: ['I'.repeat(3500)],
    research_steps: ['F'.repeat(5000)],
  });
  assert.equal(payload.subject.length, 180);
  assert.equal(payload.hypothesis.length, 2000);
  assert.equal(payload.product_category.length, 160);
  assert.equal(payload.niche.length, 160);
  assert.equal(payload.ip_notes.length, 3000);
  assert.equal(payload.findings.length, 4000);
});
