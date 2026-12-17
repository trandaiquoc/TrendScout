function lines(values) {
  return (Array.isArray(values) ? values : []).filter(value => typeof value === 'string' && value.trim())
    .map(value => `- ${value.trim()}`).join('\n') || '- None recorded';
}

export function buildProductResearchMarkdown(idea, generatedAt = new Date().toISOString()) {
  const recommendation = idea?.recommendation && typeof idea.recommendation === 'object'
    ? idea.recommendation : {};
  const assessment = recommendation.opportunity_assessment && typeof recommendation.opportunity_assessment === 'object'
    ? recommendation.opportunity_assessment : {};
  const trend = assessment.trend_attention && typeof assessment.trend_attention === 'object'
    ? assessment.trend_attention : {};
  const scoring = assessment.opportunity_scoring && typeof assessment.opportunity_scoring === 'object'
    ? assessment.opportunity_scoring : {};
  const exportResearch = assessment.export_research && typeof assessment.export_research === 'object'
    ? assessment.export_research : {};
  const dimensions = (Array.isArray(scoring.dimensions) ? scoring.dimensions : []).map(item =>
    `- ${item.criterion || 'unknown'} (${item.weight ?? 'unknown'}%): ${item.score ?? 'UNKNOWN'} — ${item.status || 'UNKNOWN'}; evidence: ${(item.evidence_ids || []).join(', ') || 'none'}`)
    .join('\n') || '- Scoring dimensions are unavailable';
  const facts = (Array.isArray(trend.evidence) ? trend.evidence : []).map(item =>
    `- ${[item.source_id, item.algorithm_id && `${item.algorithm_id} v${item.version || ''}`, item.status,
      item.metric, item.value == null ? null : `${item.value}${item.unit ? ` ${item.unit}` : ''}`,
      item.observation_date, item.reason_code].filter(Boolean).join(' · ')}`)
    .join('\n') || '- No measured trend result is attached';
  const questions = (Array.isArray(exportResearch.missing_research) ? exportResearch.missing_research : [])
    .map(item => `- ${item.field || 'research'} (${item.status || 'UNKNOWN'}): ${item.question || 'Research required'}`)
    .join('\n') || '- No export research questions were saved';
  const hypotheses = Object.entries(exportResearch.ai_hypotheses || {})
    .flatMap(([key, value]) => (Array.isArray(value) ? value : [value])
      .filter(item => typeof item === 'string' && item.trim()).map(item => `- ${key}: ${item}`))
    .join('\n') || '- No AI hypothesis is attached';
  const lineage = idea?.lineage && typeof idea.lineage === 'object' ? idea.lineage : {};
  const provider = lineage.model_provider && typeof lineage.model_provider === 'object'
    ? lineage.model_provider : {};
  const keywords = Array.isArray(recommendation.related_keyword_ids) ? recommendation.related_keyword_ids : [];
  const evidenceIds = Array.isArray(recommendation.supporting_evidence_ids) ? recommendation.supporting_evidence_ids : [];
  const businessContract = recommendation.business_contract && typeof recommendation.business_contract === 'object'
    ? recommendation.business_contract : {};
  return [
    `# Product research brief — ${recommendation.product_name || idea?.id || 'Product Idea'}`,
    '',
    `Generated: ${generatedAt}`,
    `Product Idea: ${idea?.id || 'unknown'} (${idea?.origin || 'AI recommendation'})`,
    `Assessment method: ${assessment.version || 'unavailable'}`,
    `Scoring method: ${scoring.version || 'unavailable'}`,
    `Export method: ${exportResearch.version || 'unavailable'} (${exportResearch.status || 'UNKNOWN'})`,
    '',
    '## Scope and conclusion',
    '',
    `- Product category: ${recommendation.product_category || 'UNKNOWN'}`,
    `- Product hypothesis: ${recommendation.product_name || 'UNKNOWN'} (${businessContract.idea_type || 'PRODUCT_HYPOTHESIS'})`,
    `- Physical identity: ${businessContract.physical_product_identity || 'REVIEW_REQUIRED'}; ${recommendation.material_state || 'UNKNOWN'} / ${recommendation.physical_form_type || 'UNKNOWN'}. ${recommendation.physical_form || 'Form description unavailable'}`,
    `- Research candidate: ${businessContract.research_candidate || 'REVIEW_REQUIRED'}`,
    `- Review reasons: ${(businessContract.review_reasons || []).join(', ') || 'none'}`,
    `- Commercial status: ${businessContract.commercial_opportunity || 'NOT_VALIDATED'}`,
    `- Intended use: ${recommendation.intended_use || 'UNKNOWN'}`,
    `- Research route: ${exportResearch.origin_country?.value || 'Vietnam'} to ${exportResearch.destination_country?.value || 'United States'}; both are requested scope, not verified capability.`,
    `- Opportunity score: ${scoring.score ?? 'UNKNOWN'} (${scoring.status || 'INSUFFICIENT_EVIDENCE'}); known evidence weight ${scoring.known_weight_percent ?? 0}/100.`,
    `- Commercial opportunity confirmed: ${exportResearch.commercial_opportunity_confirmed === true ? 'yes' : 'no'}.`,
    '- This brief does not establish demand, manufacturing capability, price, profitability, or export compliance.',
    '',
    '## Source-observed facts and trend lineage',
    '',
    facts,
    `- Related keyword record IDs: ${keywords.join(', ') || 'none'}`,
    `- Supporting evidence IDs: ${evidenceIds.join(', ') || 'none'}`,
    `- Provider/model: ${provider.provider || provider.provider_name || 'unknown'} / ${provider.model || provider.resolved_model || 'unknown'}`,
    `- Prompt/schema/policy: ${[lineage.prompt_version, lineage.schema_version, lineage.transfer_policy_version].filter(Boolean).join(' / ') || 'not recorded'}`,
    '',
    '## AI-inferred hypotheses (not verified facts)',
    '',
    hypotheses,
    '',
    '## Product research inputs',
    '',
    '### Assumptions',
    '',
    lines(recommendation.assumptions),
    '',
    '### Unknowns',
    '',
    lines(recommendation.unknowns),
    '',
    '### Research requirements',
    '',
    lines(recommendation.research_requirements),
    '',
    '## Evidence scoring',
    '',
    `- Status: ${scoring.status || 'INSUFFICIENT_EVIDENCE'}`,
    `- Semantics: ${scoring.score_semantics || 'Evidence rating only; not a sales probability or financial forecast.'}`,
    `- Minimum evidence weight: ${scoring.minimum_known_weight_percent ?? 'unknown'}%; market and export criteria must both have verified evidence.`,
    dimensions,
    '',
    '## Export research questions',
    '',
    questions,
    '',
    '## Assumptions',
    '',
    lines(exportResearch.assumptions),
    '',
    '## Owner-entered marketplace references',
    '',
    '- References, if present in the Product Idea, are owner-entered and have not been independently verified or used as accepted market evidence.',
    '',
  ].join('\n');
}
