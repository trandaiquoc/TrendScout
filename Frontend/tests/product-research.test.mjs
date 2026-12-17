import assert from 'node:assert/strict';
import test from 'node:test';
import { buildProductResearchMarkdown } from '../public/modules/product-research.js';

test('product research export preserves hypotheses, lineage, unknown scores, and export questions', () => {
  const brief = buildProductResearchMarkdown({
    id: 'idea-example',
    recommendation: {
      product_name: 'Unvalidated home storage concept',
      product_category: 'Home organization',
      material_state: 'SOLID', physical_form_type: 'FINISHED_GOOD',
      physical_form: 'A formed wood organizer with several compartments.',
      intended_use: 'Store household items.',
      assumptions: ['The compartments suit a common storage task.'],
      unknowns: ['User preferences have not been researched.'],
      research_requirements: ['Which storage needs should be interviewed?'],
      business_contract: { idea_type: 'PRODUCT_HYPOTHESIS',
        physical_product_identity: 'ESTABLISHED', research_candidate: 'READY_FOR_RESEARCH',
        commercial_opportunity: 'NOT_VALIDATED' },
      related_keyword_ids: ['keyword-live'],
      supporting_evidence_ids: ['obs-live-1'],
      opportunity_assessment: {
        version: 'product-opportunity-v8',
        trend_attention: { status: 'SOURCE_ATTENTION_ONLY', evidence: [], source_ids: ['google_trends_bulk'] },
        opportunity_scoring: {
          version: 'export-opportunity-evidence-v1', status: 'INSUFFICIENT_EVIDENCE',
          score: null, known_weight_percent: 0, minimum_known_weight_percent: 60,
          dimensions: [{ criterion: 'market_evidence', weight: 15, status: 'UNKNOWN', score: null }],
        },
        export_research: {
          version: 'export-research-plan-v1', status: 'RESEARCH_PLAN_ONLY',
          commercial_opportunity_confirmed: false,
          ai_hypotheses: { product_relevance: 'AI inference only' },
          missing_research: [{ field: 'manufacturing_capability', status: 'UNKNOWN',
            question: 'Which manufacturers can verify capability?' }],
          assumptions: ['Target geography is a research scope.'],
        },
      },
    },
    lineage: { prompt_version: 'prompt-v1', transfer_policy_version: 'policy-v1',
      model_provider: { provider: 'groq', model: 'small-model' } },
  }, '2026-12-17T00:00:00Z');
  assert.match(brief, /INSUFFICIENT_EVIDENCE/);
  assert.match(brief, /Opportunity score: UNKNOWN/);
  assert.match(brief, /AI-inferred hypotheses/);
  assert.match(brief, /Product hypothesis: Unvalidated home storage concept \(PRODUCT_HYPOTHESIS\)/);
  assert.match(brief, /Physical identity: ESTABLISHED; SOLID \/ FINISHED_GOOD/);
  assert.match(brief, /Commercial status: NOT_VALIDATED/);
  assert.match(brief, /The compartments suit a common storage task/);
  assert.match(brief, /Which storage needs should be interviewed/);
  assert.match(brief, /Which manufacturers can verify capability/);
  assert.match(brief, /obs-live-1/);
  assert.match(brief, /prompt-v1 \/  \/ policy-v1|prompt-v1 \/ policy-v1/);
  assert.match(brief, /does not establish demand/);
  assert.doesNotMatch(brief, /commercial opportunity confirmed: yes/i);
});
